# hw-doc-agent

AI-assisted hardware documentation generator. Upload engineering files (BOM, pin maps,
datasheets, firmware config, board photos); the system extracts a verified hardware profile,
an engineer approves it, and an LLM writes the prose while every number comes from the
approved profile.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design and 12-week roadmap.

## Status

**Phase 1 (skeleton) — done**
- FastAPI API: single-user auth, projects, file uploads (type detection, dedupe by SHA-256, size limits), jobs
- Postgres 16 + pgvector, Alembic migrations
- Postgres-backed job queue (`FOR UPDATE SKIP LOCKED`), worker with retries/backoff, heartbeats,
  stale-job recovery, cancellation, and LLM-gated jobs that wait while the Kaggle backend is offline
- React + Vite + Tailwind UI: login, projects, drag-and-drop upload, file type editing, job progress
- CI: ruff + pytest (against real Postgres) + frontend type check/build

**Phase 2 (deterministic extraction) — done**
- Extractors for CSV/TSV/XLSX (BOM, pin maps, spec tables), PDF text and tables (PyMuPDF),
  firmware configs (JSON/YAML/TOML/INI/C headers), Markdown and text
- One `HardwareProfile` per extraction with provenance on every value (file, location, raw text,
  method, confidence), unit normalization (pint), per-category source precedence and conflict detection
- Component datasheets namespaced under `component.<MPN>.*`; interfaces derived from pin names
- Immutable profile versions, profile API, and a profile viewer in the UI (specs, pins, BOM,
  interfaces, sources and warnings, JSON download)
- Golden-set evaluator (`app.eval.score`) and a sample project in `samples/rs485-gateway/`

**Phase 3 (Gate 1 review) — done**
- Per-field decisions on a draft profile: accept, choose another source, edit (parsed and unit-checked),
  or mark a required field not applicable; each with who, when and an optional note
- Approval is blocked while conflicts or missing required fields remain; approved versions are frozen,
  and the previous approved version becomes superseded
- Decisions carry over to the next extraction when a field's readings are unchanged
- Unit-aware diff of any two versions (fields, pins, BOM, interfaces) and a deterministic Change Log
  from approved versions (page + Markdown download)
- Per-project source precedence, edited in the UI

**Phase 4 (document generation) — done**
- Datasheet / Technical Specification, Pin & Wiring Guide and Quick Start generated from an approved
  profile: tables rendered by code, prose written by the LLM using `{{placeholders}}` only
- Validator: unknown keys and typed values are errors (one retry, then the section is left out and the
  document marked *needs attention*); typed values equal to an approved value are auto-linked
- Hybrid retrieval over source files: Postgres full-text + optional pgvector embeddings, merged with RRF
- Versioned documents with per-section checks (values used, sources, draft), Markdown download;
  generation waits in `waiting_for_llm` while the model is offline
- Qwen3 "thinking" disabled per request (Ollama `reasoning_effort`, vLLM `chat_template_kwargs`)

**Phase 5 (vision suggestions) — done**
- `analyze_images` job: product/PCB images and scanned PDFs (no text layer) are read by a vision model
  (Qwen2.5-VL); readings are cached per file (sha256 + model + prompt version), so extraction never calls the GPU
- The vision model never sets electrical values: it may only suggest model, revision, LEDs, buttons and
  switches (`method=vision`, confidence 0.5) — those fields are `ai_suggested` and must be accepted,
  edited or rejected at Gate 1
- Checks: connector labels vs the pin map, chip markings vs the BOM; mismatches become non-blocking
  warnings and are drawn on the image (Images tab, boxes are approximate)
- Scanned PDFs are transcribed page by page; facts from the transcript are suggestions, never pins or BOM
- The queue gates jobs per backend: vision jobs wait for the vision model, text jobs for the text model

**Phase 6 (Gate 2 and export) — done**
- Gate 2 review of each generated document: edit a prose section (the reviewer's text goes through the
  same value check as the model's), regenerate one section with an optional request, leave sections out;
  approval is blocked while a section fails the check or the document is older than the latest approved
  profile; approved documents are frozen and the previous one is superseded; every change is logged
- Exports from one intermediate block format: Markdown, standalone HTML, PDF (PyMuPDF, no browser) and
  Word (python-docx); drafts are marked DRAFT in every format
- Product / PCB images in the Datasheet and the Pin & Wiring Guide
- Review metrics on approval: sections changed, edits, regenerations, character edit distance

All six planned phases are done. Possible next steps: a real-world golden set with an eval table here,
the Kaggle serving notebook, and a demo video.

Guides (PDF): [Complete Project & Interview Guide](docs/guides/hw-doc-agent%20Complete%20Project%20%26%20Interview%20Guide.pdf) ·
[Hands-on Run Book](docs/guides/hw-doc-agent%20Hands-on%20Run%20Book.pdf)

## Try it with the sample project

Create a project, upload everything in `samples/rs485-gateway/`, and click **Extract profile**.
The README in that folder deliberately disagrees on operating temperature, so you should see one conflict.
Resolve it in the Gate 1 banner's open items, approve, then open the Change Log.
With a vision model configured, click **Analyze images**: `PCB_top.png` gives LED and button suggestions
and two planted image checks (U3 marked TJA1051T vs the BOM, and a J5 SWD header missing from the pin map).
Then generate the Datasheet, review it at Gate 2 (edit or regenerate a section), approve it and export PDF or Word.

Score extraction against the golden set:

```powershell
cd backend
uv run python -X utf8 -m app.eval.score ../samples/rs485-gateway ../eval/golden/rs485-gateway.json --out ../eval/results/rs485-gateway.json
```

## Run locally

Requirements: Docker Desktop, [uv](https://docs.astral.sh/uv/), Node 24.

```powershell
Copy-Item .env.example .env        # then edit secrets
docker compose up -d db
```

### Backend

On most machines:

```powershell
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn app.main:app --reload      # API on :8000
uv run python -m app.worker               # in a second terminal
uv run pytest
```

On Windows machines where an Application Control policy blocks `.venv\Scripts\python.exe`
(you'll see `os error 4551`), use the helper instead. It runs uv's managed Python 3.12 with
the locked dependencies installed in `backend\.pydeps`:

```powershell
cd backend
.\py.ps1 sync
.\py.ps1 -m alembic upgrade head
.\py.ps1 -m uvicorn app.main:app --reload
.\py.ps1 -m app.worker
.\py.ps1 -m pytest
```

### Frontend

```powershell
cd frontend
npm install
npm run dev        # http://localhost:5173 (proxies /api to :8000)
```

Sign in with `AUTH_USERNAME` / `AUTH_PASSWORD` from `.env`.

### Everything in Docker

```powershell
docker compose --profile app up --build    # db + api + worker; run the frontend with npm
```

## Connecting the LLM (Kaggle)

Set `LLM_BASE_URL` / `VLM_BASE_URL` (OpenAI-compatible, ending in `/v1`) and `LLM_API_KEY` in `.env`,
then restart the API and worker. Jobs marked **LLM** stay in *waiting for LLM* until the endpoint
answers, then run automatically. The `llm_ping` job is a quick end-to-end check.
For local testing without Kaggle, Ollama works too: `LLM_BASE_URL=http://localhost:11434/v1`.

For the best results, run the larger models on Kaggle's free T4 GPUs with
[kaggle/hw-doc-agent-models.ipynb](kaggle/hw-doc-agent-models.ipynb). Step-by-step instructions are in
[kaggle/README.md](kaggle/README.md).

## Layout

```
backend/   FastAPI app, worker, Alembic migrations, tests
frontend/  React + Vite + Tailwind
samples/   Sample hardware project (and the script that generates it)
eval/      Golden sets and eval results
docs/      Architecture, plan, and the PDF guides (docs/guides)
```
