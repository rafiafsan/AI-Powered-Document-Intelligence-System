from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Ensure backend/ is on sys.path
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Configure an isolated SQLite DB and uploads directory for each test."""
    db_file = tmp_path / "test_docupulse.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))

    # Reload settings & database engine cleanly
    from app import config, database

    config.settings.database_url = f"sqlite:///{db_file.as_posix()}"
    config.settings.upload_dir = str(upload_dir)

    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import NullPool

    new_engine = create_engine(
        config.settings.database_url,
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
        future=True,
    )

    @event.listens_for(new_engine, "connect")
    def _pragmas(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL;")
        cur.execute("PRAGMA synchronous=NORMAL;")
        cur.execute("PRAGMA busy_timeout=30000;")
        cur.execute("PRAGMA foreign_keys=ON;")
        cur.close()

    database.engine = new_engine
    database.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=new_engine, future=True)

    from app.services import worker_queue
    worker_queue.SessionLocal = database.SessionLocal

    database.init_db()
    return tmp_path
