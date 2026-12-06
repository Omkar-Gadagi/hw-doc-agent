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

Next: Phase 2, deterministic extraction → `HardwareProfile`.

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

## Layout

```
backend/   FastAPI app, worker, Alembic migrations, tests
frontend/  React + Vite + Tailwind
docs/      Architecture and plan
```
