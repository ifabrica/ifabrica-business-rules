"""Fixtures de integração: exigem PostgreSQL do docker compose."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from ifabrica.config import Settings
from ifabrica.errors import IfabricaError
from ifabrica.storage.postgres import apply_migrations, connect
from ifabrica.storage.seed import seed_rules

REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = REPO_ROOT / "examples" / "ecommerce-demo" / "rules"
DEFAULT_TEST_DB_URL = os.environ.get(
    "IFABRICA_TEST_DATABASE_URL", "postgresql://ifabrica:ifabrica@localhost:5433/ifabrica"
)


@pytest.fixture(scope="session")
def db_url() -> str:
    return DEFAULT_TEST_DB_URL


@pytest.fixture(scope="session")
def db_settings(db_url: str) -> Settings:
    settings = Settings(
        database_url=db_url,
        embedding_provider="disabled",
        mcp_readonly=False,
        db_connect_timeout=2,
    )
    try:
        with connect(settings) as conn:
            conn.execute("SELECT 1")
    except IfabricaError as exc:
        pytest.skip(f"PostgreSQL de integração indisponível em {db_url}: {exc}")
    apply_migrations(settings)
    return settings


@pytest.fixture()
def seeded_db(db_settings: Settings) -> Iterator[Settings]:
    """Banco limpo com as 15 regras do projeto-exemplo (sem embeddings)."""
    seed_rules(db_settings, RULES_DIR, reset=True, embed=False)
    yield db_settings


@pytest.fixture()
def live_env(seeded_db: Settings, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """Ambiente para subprocessos (servidor MCP/CLI/hooks) apontando para o banco de teste."""
    monkeypatch.setenv("IFABRICA_DATABASE_URL", seeded_db.database_url)
    monkeypatch.setenv("IFABRICA_EMBEDDING_PROVIDER", "disabled")
    monkeypatch.delenv("IFABRICA_MCP_COMMAND", raising=False)
    monkeypatch.delenv("IFABRICA_BYPASS", raising=False)
    monkeypatch.delenv("IFABRICA_APPROVAL_TOKEN", raising=False)
    # garante que os hooks encontrem o console script do ambiente virtual
    bin_dir = os.path.dirname(sys.executable)
    monkeypatch.setenv("PATH", bin_dir + os.pathsep + os.environ.get("PATH", ""))
    return seeded_db
