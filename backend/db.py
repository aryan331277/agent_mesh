"""SQLite database engine, table initialization, and session helpers."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

# Import models so SQLModel metadata includes every table before create_all.
from backend import models as _models  # noqa: F401

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "agent_network.db"
DEFAULT_DB_URL = f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"


def get_db_url() -> str:
    """Resolve the database URL from env or use the local SQLite default."""
    return os.getenv("AGENT_NETWORK_DB_URL", DEFAULT_DB_URL)


def create_db_engine(db_url: str | None = None) -> Engine:
    """Create a SQLite-compatible SQLAlchemy engine."""
    url = db_url or get_db_url()
    connect_args = {"check_same_thread": False, "timeout": 15} if url.startswith("sqlite") else {}
    return create_engine(url, echo=False, connect_args=connect_args)


def _migrate_audit_hash_columns(engine: Engine) -> None:
    """Add prev_hash/entry_hash to pre-existing SQLite DBs and backfill once."""
    if not str(engine.url).startswith("sqlite"):
        return
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(auditevent)")).fetchall()
        }
        added = False
        if "prev_hash" not in cols:
            conn.execute(
                text(f"ALTER TABLE auditevent ADD COLUMN prev_hash TEXT NOT NULL DEFAULT '{'0' * 64}'")
            )
            added = True
        if "entry_hash" not in cols:
            conn.execute(
                text("ALTER TABLE auditevent ADD COLUMN entry_hash TEXT NOT NULL DEFAULT ''")
            )
            added = True
    if added:
        from backend.core.audit import GENESIS_HASH, compute_audit_hash
        from sqlmodel import select

        with Session(engine) as session:
            rows = list(session.exec(select(_models.AuditEvent).order_by(_models.AuditEvent.id.asc())).all())
            prev = GENESIS_HASH
            for row in rows:
                row.prev_hash = prev
                row.entry_hash = compute_audit_hash(
                    prev_hash=prev,
                    timestamp=row.timestamp,
                    actor_id=row.actor_id,
                    action=row.action,
                    target_id=row.target_id,
                    contract_id=row.contract_id,
                    reason=row.reason,
                    metadata_json=row.metadata_json or {},
                )
                prev = row.entry_hash
                session.add(row)
            session.commit()


def init_db(engine: Engine) -> None:
    """Create all database tables if they do not yet exist."""
    SQLModel.metadata.create_all(engine)
    _migrate_audit_hash_columns(engine)


def session_generator(engine: Engine) -> Iterator[Session]:
    """Yield a managed SQLModel session for FastAPI dependencies."""
    with Session(engine) as session:
        yield session
