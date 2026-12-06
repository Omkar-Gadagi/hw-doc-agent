# hw-doc-agent — Architecture & Plan (v1.1, revised)

> AI-assisted hardware documentation generator. Deterministic extraction is the
> source of truth, the LLM writes prose only, and every number in the output is
> traceable to a source file. Engineers approve at two points.

---

## 1. What changed from v1.0 (and why)

| # | v1.0 | v1.1 | Why |
|---|------|------|-----|
| 1 | 12 document types, 12 input types | **V1: 4 documents; text inputs + product/PCB images.** Everything else is V2. | A finished, measured 4-doc system beats a half-built 12-doc one. |
| 2 | Kaggle called directly as a backend | **One OpenAI-compatible client.** Kaggle stays the main dev GPU, but it runs **vLLM's OpenAI-compatible server** in the notebook, exposed through a tunnel. Ollama is the local fallback; vLLM in prod. Jobs that need the LLM **wait in the queue** while Kaggle is offline. | Kaggle gives bigger, more accurate models than the 6 GB laptop GPU. Because Kaggle, Ollama and prod vLLM all speak the same protocol, switching = changing `base_url` + `model`, and manual session starts don't break the app. |
| 3 | LLM writes prose containing numbers, checker verifies afterwards | **Slot-based generation.** LLM must write `{{spec.supply_voltage}}`-style references; the renderer fills values from the approved profile. Checker rejects any bare number/unit the LLM wrote. | Removes the hallucination class instead of detecting it. This is the core idea of the project. |
| 4 | Global source-of-truth order (Excel > BOM > … > PCB image) | **Per-field-category precedence + explicit conflicts.** e.g. product ratings: spec sheet > datasheet; component abs-max: component datasheet > everything. Disagreements become `conflict` fields shown at Gate 1, never silently resolved. | A single global order is wrong for real hardware (a BOM is not authoritative on a regulator's input range). |
| 5 | Qdrant (3 collections) + PostgreSQL | **PostgreSQL + pgvector** only. Templates/standards are loaded directly, not retrieved. RAG is used only for long unstructured datasheet text. | One fewer service; per-project corpora are small; templates don't need similarity search. |
| 6 | Docling + PaddleOCR + OpenCV | **Docling (built-in OCR) + PyMuPDF + pandas/openpyxl + OpenCV (image prep only) + a vision model on Kaggle.** No PaddleOCR. | PaddleOCR GPU on Windows is painful; Docling already does layout + OCR + tables. The vision model reads labels/connectors far better than OCR on photos. |
| 7 | FastAPI BackgroundTasks + 3s polling | **DB-backed job table + separate worker process** (`SELECT … FOR UPDATE SKIP LOCKED`). UI polls or uses SSE. Still no Redis. | BackgroundTasks die with the API process and can't be retried. |
| 8 | Untyped `Hardware_Profile.json` | **Versioned Pydantic schema** with normalized units (`pint`), provenance list, status enum. Profile versions are immutable snapshots. | Enables unit-aware consistency checks and a *deterministic* changelog (diff of two versions). |
| 9 | docxtpl + WeasyPrint | **Canonical document model (section JSON → Markdown/HTML)**, then exporters: HTML→PDF via Playwright/Chromium, DOCX via `python-docx`/docxtpl. | WeasyPrint needs GTK on Windows; one intermediate format keeps exporters trivial. |
| 10 | Auth in week 1 | **Single-user JWT/basic auth stub**; real auth later. | Not the interesting part; don't spend week 1 on it. |
| 11 | No evaluation plan | **Golden dataset + metrics from week 3** (see §9). | This is what makes the project credible to reviewers and recruiters. |

---

## 2. V1 scope

**Inputs**
- BOM (`.csv`, `.xlsx`)
- Pin mapping / spec sheet (`.xlsx`, `.csv`)
- Component & product datasheets (`.pdf`)
- Firmware config (`.json`, `.yaml`, `.h` `#define`s) and `README.md`
- Product and PCB images (`.jpg`, `.png`) — vision model, **suggestions and checks only**
- Schematics: KiCad netlist/`.kicad_sch` parsed deterministically if available; schematic images go to the vision model as suggestions

**How images are used (V1 rules)**
- The vision model never sets an electrical value. Everything it reads becomes
  `ai_suggested` (with the image + bounding box as provenance) and must pass Gate 1.
- Checks it runs: connector count/labels vs pin map, silkscreen part numbers vs BOM,
  LEDs/buttons/switches present, board markings and revision.
- Mismatches become `conflict` fields (e.g. "pin map lists J3, not visible on PCB photo").
- Approved images are also placed in the generated docs (product photo, annotated connector view).

**Outputs**
1. Product Datasheet / Technical Specification
2. Pin Description & Wiring Guide
3. Quick Start Guide
4. Version Change Log (deterministic diff between profile versions — no LLM)

**V2:** User Manual, Installation, Maintenance,
Troubleshooting, FAQ, Firmware Release Notes, multi-user auth, company-standards RAG.

---

## 3. Architecture

```text
React + Vite + Tailwind (Upload · Gate 1 Profile Review · Gate 2 Doc Review · Exports)
                                   │ REST (+ SSE for job progress)
┌──────────────────────────────────▼──────────────────────────────────────────┐
│ FastAPI API                                                                  │
│  projects · uploads · profile versions · review actions · jobs · exports     │
└──────────────┬───────────────────────────────────────────────┬──────────────┘
               │ enqueue (jobs table)                          │
┌──────────────▼──────────────────────┐        ┌───────────────▼─────────────┐
│ Worker process                       │        │ PostgreSQL 16 + pgvector     │
│                                      │◄──────►│ projects, files, jobs,       │
│ 1. Extractors (deterministic)        │        │ profile_versions (JSONB),    │
│    BOM · pinmap · firmware · Docling │        │ fields, conflicts, docs,     │
│ 2. Profile Builder                   │        │ chunks(embedding)            │
│    merge → precedence → conflicts    │        └──────────────────────────────┘
│ 3. AI Gap-Filler + Image Checker     │        ┌──────────────────────────────┐
│    datasheet chunks → suggestions    │◄──────►│ File store (local disk / S3) │
│    images → VLM → suggestions/       │        └──────────────────────────────┘
│    conflicts (status = ai_suggested) │
│ ── Gate 1: engineer approves ──      │
│ 4. Prompt Builder                    │        ┌──────────────────────────────┐
│    approved profile + template +     │        │ LLM client (OpenAI protocol) │
│    retrieved datasheet chunks        │◄──────►│ dev: Kaggle vLLM via tunnel  │
│ 5. Section Generator (slots only)    │        │ fallback: Ollama (laptop)    │
│                                      │        │ prod: vLLM (Qwen3-32B etc.)  │
│ 6. Deterministic Renderer            │        └──────────────────────────────┘
│    fills slots, builds BOM/pin/      │
│    rating tables from profile        │
│ 7. Consistency Checker               │
│    no bare numbers · units · refs ·  │
│    required sections · coverage      │
│ ── Gate 2: engineer approves ──      │
│ 8. Exporters: MD · HTML · PDF · DOCX │
└──────────────────────────────────────┘
```

### Request flow
```
upload → extract job → profile v1 (draft, with conflicts)
      → Gate 1 (edit / resolve / approve)  → profile v1 (approved, immutable)
      → generate job (per doc, per section) → draft doc
      → consistency report → Gate 2 (edit / regenerate section / approve)
      → export → published doc linked to profile version
```

---

## 4. Hardware profile schema (core)

```python
class Provenance(BaseModel):
    file_id: UUID
    locator: str            # "sheet=Pins!row=14", "page=3/table=2", "line=42"
    raw_text: str           # exact source snippet
    method: Literal["deterministic", "ocr", "llm"]
    confidence: float       # 1.0 for deterministic parses

class Field(BaseModel):
    key: str                # "power.input_voltage.max"
    value: str | float | int | bool | None
    unit: str | None        # normalized via pint ("V", "mA", "mm")
    status: Literal["extracted", "ai_suggested", "conflict",
                    "missing", "approved", "edited"]
    sources: list[Provenance]   # >1 when sources agree or conflict
    approved_by: str | None

class HardwareProfile(BaseModel):
    schema_version: str
    product: dict[str, Field]        # name, model, revision, dimensions…
    power: dict[str, Field]
    interfaces: list[Interface]      # UART, RS485, CAN, USB, Ethernet…
    pins: list[Pin]                  # connector, pin, signal, dir, voltage, notes
    bom: list[BomLine]
    firmware: dict[str, Field]
    environmental: dict[str, Field]
```

Precedence lives in a config table (`field_category → ordered source types`), not in code.

---

## 5. Slot-based generation (anti-hallucination contract)

Prompt contract for every section:
- You receive the approved profile as a list of `key: value unit` lines.
- Refer to any value **only** as `{{key}}`. Never write digits with units.
- Tables are not yours to write; insert `[[table:pins]]`, `[[table:bom]]`, `[[table:ratings]]`.
- Output JSON: `{ "section": "...", "markdown": "...", "used_keys": [...] }`.

Renderer then: resolves `{{key}}` → formatted value; fails on unknown keys;
renders tables from the profile.

Checker then:
- regex for bare numerics+units (`\d+(\.\d+)?\s?(V|mA|A|MHz|mm|°C|…)`) outside rendered slots → error
- unknown/unapproved keys → error
- required sections per doc template present → error if missing
- coverage: % of "must-mention" keys actually referenced → warning
- (later) LLM-as-judge pass for contradictions in prose → warning

---

## 6. Tech stack (V1)

| Layer | Choice |
|---|---|
| Frontend | React + Vite + TypeScript + Tailwind + TanStack Query |
| API | FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic |
| Worker | Plain Python process polling `jobs` table |
| DB | PostgreSQL 16 + pgvector (Docker) |
| Parsing | pandas + openpyxl, Docling, PyMuPDF, PyYAML, `pint` |
| Embeddings | `BAAI/bge-small-en-v1.5` (CPU is fine) |
| LLM client | `openai` SDK against any OpenAI-compatible endpoint |
| Dev LLM (main) | Kaggle notebook (2× T4, 16 GB each) running vLLM: text model Qwen3-14B (AWQ 4-bit) on GPU 0, vision model Qwen2.5-VL-7B or Qwen3-VL-8B (AWQ) on GPU 1, exposed with a cloudflared tunnel |
| Dev LLM (fallback) | Ollama on the laptop: `qwen3:8b` Q4 — for wiring/debugging when Kaggle is off, not for quality runs |
| Prod LLM | vLLM serving a Qwen3-32B-class text model + a VL model |
| Images | Pillow + OpenCV (resize, deskew, crop connectors before sending to the VLM) |
| Export | Markdown → HTML (Jinja) → PDF (Playwright Chromium); DOCX (python-docx) |
| Tooling | uv, ruff, pytest, Docker Compose, GitHub Actions CI |

**Your laptop (Ryzen 5 7235HS, 24 GB RAM, RTX 3050 6 GB)** handles everything in V1:
Postgres, API, worker, Docling, embeddings, and an 8B Q4 model via Ollama.
Recommended: Docker Desktop with WSL2; run Python in WSL2 to avoid Windows-only parser issues.

---

## 7. Repository layout

```
hw-doc-agent/
├── backend/
│   ├── app/
│   │   ├── api/            # routers
│   │   ├── core/           # config, db, auth
│   │   ├── models/         # SQLAlchemy
│   │   ├── schemas/        # Pydantic (profile lives here)
│   │   ├── extractors/     # bom.py, pinmap.py, firmware.py, pdf.py
│   │   ├── profile/        # builder, precedence, conflicts, diff
│   │   ├── llm/            # client, prompts, section generator
│   │   ├── render/         # slots, tables, checker
│   │   ├── export/         # md, html, pdf, docx
│   │   └── worker.py
│   ├── alembic/
│   └── tests/
├── frontend/
├── templates/              # doc templates (sections, required keys)
├── eval/                   # golden projects + scoring scripts
├── docker-compose.yml
└── docs/
```

---

## 8. Roadmap (12 weeks)

| Weeks | Milestone | Done when |
|---|---|---|
| 1–2 | Skeleton | Compose up (Postgres+pgvector), FastAPI + Alembic, projects/uploads API, jobs table + worker, React upload page, CI with ruff+pytest |
| 3–4 | Deterministic extraction | BOM, pin map, firmware, Docling PDF tables → `HardwareProfile` with provenance; unit normalization; **golden set v0 + extraction metrics** |
| 5–6 | Gate 1 | Precedence config, conflict detection, profile versioning + diff, review UI (source snippet next to each field), approve → immutable version; Change Log doc (no LLM) |
| 7–8 | LLM + vision layer | Kaggle notebook (vLLM text + VL, tunnel), OpenAI-compatible client with provider health check and queue-while-offline, Ollama fallback, datasheet chunking + pgvector, AI gap-filler, **image checker** (connectors/labels/part numbers vs profile → suggestions + conflicts) |
| 9–10 | Generation | Section generator with slot contract, renderer, tables, images in docs, consistency checker, 3 LLM docs end-to-end |
| 11–12 | Gate 2 + ship | Section edit/regenerate, exports (MD/HTML/PDF/DOCX), eval report, demo video, README with architecture + numbers |

**Schedule risk:** images add ~1.5–2 weeks of work. If weeks 7–8 slip, cut the
annotated connector view first, then KiCad parsing; keep the vision checks.

---

## 8a. Running the Kaggle backend

Kaggle sessions are started by hand when needed (max ~12 h; weekly GPU quota ~30 h).

1. Open the `kaggle/serve.ipynb` notebook (kept in this repo), GPU = T4 ×2, Internet = on.
2. It starts two vLLM servers (text on :8000, vision on :8001) and a cloudflared tunnel.
3. Copy the printed tunnel URLs into `.env` → `LLM_BASE_URL`, `VLM_BASE_URL`, plus a shared `LLM_API_KEY`
   (vLLM `--api-key`) so the tunnel isn't open to anyone.
4. The worker sees the provider become healthy and runs queued AI jobs. When the session ends,
   new AI jobs wait as `waiting_for_llm`; deterministic extraction keeps working.

Notes: load models from Kaggle Models/Datasets to avoid re-downloading each session;
pin the vLLM version in the notebook; check Kaggle's terms for tunnelled use before relying on it beyond prototyping.

---

## 9. Evaluation (what makes this portfolio-grade)

**Golden set:** 3–5 open-hardware products with public BOMs, pinouts and datasheets
(e.g. Raspberry Pi Pico, an Arduino board, 1–2 open KiCad projects with an RS485 or CAN transceiver).
Hand-label the expected profile once.

**Metrics**
- Extraction precision / recall per field category
- Conflict detection recall (inject known conflicts)
- **Numeric fidelity:** % of numbers in generated docs that match the approved profile (target 100%; slot design should guarantee it)
- Checker catch rate on deliberately corrupted docs
- Image checks: connector/label detection accuracy vs hand labels; text model 14B vs 8B on the same golden set (shows *why* you used Kaggle)
- Section completeness vs template
- Engineer edit distance at Gate 2 and wall-clock time vs manual baseline

Publish the eval table in the README. This is the single most important thing for recruiters.
