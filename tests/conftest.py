"""Shared pytest fixtures creating an isolated SQLite database per test."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture(autouse=True)
def _force_offline_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep pytest fast, offline, and deterministic by clearing external API keys/webhooks."""
    for var in (
        "GROQ_API_KEY",
        "SLACK_WEBHOOK_URL",
        "DISCORD_WEBHOOK_TASK_BOARD",
        "DISCORD_WEBHOOK_WORK_THREADS",
        "DISCORD_WEBHOOK_SECURITY_ALERTS",
        "DISCORD_WEBHOOK_URL",
    ):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture()
def env(tmp_path: Path) -> Iterator[dict]:
    """Provide a fresh FastAPI TestClient, app, engine, and in-memory Ed25519 private keys."""
    db_file = tmp_path / "test_network.db"
    app = create_app(db_url=f"sqlite:///{db_file.as_posix()}", seed=True)
    with TestClient(app) as client:
        yield {
            "app": app,
            "client": client,
            "engine": app.state.engine,
            "keys": app.state.seed_keys,
        }
