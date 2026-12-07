"""Tests run against a real Postgres (the docker compose `db` service, database `hwdoc_test`).

Override with TEST_DATABASE_URL. Settings are configured via env vars *before* app import.
"""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://hwdoc:hwdoc@localhost:5433/hwdoc_test"
)
os.environ["DATABASE_URL"] = TEST_DB_URL
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="hwdoc-test-storage-")
os.environ["AUTH_USERNAME"] = "tester"
os.environ["AUTH_PASSWORD"] = "test-password"
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-bytes-long"
os.environ["LLM_BASE_URL"] = ""
os.environ["VLM_BASE_URL"] = ""
os.environ["EMBED_BASE_URL"] = ""
# Pin model names so a developer .env (e.g. local Ollama) can't change test results.
os.environ["LLM_MODEL"] = "qwen3-14b"
os.environ["VLM_MODEL"] = "qwen2.5-vl-7b"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, make_url, text  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import get_sessionmaker  # noqa: E402
from app.main import create_app  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _ensure_database(url: str) -> None:
    u = make_url(url)
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": u.database}
        )
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{u.database}"'))
    admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _migrated_db() -> None:
    _ensure_database(TEST_DB_URL)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["database_url"] = TEST_DB_URL
    cfg.attributes["configure_logger"] = False
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    with get_sessionmaker()() as s:
        s.execute(text("TRUNCATE jobs, project_files, projects CASCADE"))
        s.commit()


@pytest.fixture
def session_factory() -> sessionmaker[Session]:
    return get_sessionmaker()


@pytest.fixture
def db(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as s:
        yield s


@pytest.fixture
def settings():
    return get_settings()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as c:
        yield c


@pytest.fixture
def auth(client: TestClient) -> dict[str, str]:
    resp = client.post("/api/auth/login", json={"username": "tester", "password": "test-password"})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def project(client: TestClient, auth: dict[str, str]) -> dict:
    resp = client.post("/api/projects", json={"name": "RS485 Gateway"}, headers=auth)
    assert resp.status_code == 201
    return resp.json()
