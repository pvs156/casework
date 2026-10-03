"""Engine factory, time helpers and the demo-database guard."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool

from .schema import FIXTURE_TABLES, metadata


class RefusedNonDemoDatabase(RuntimeError):
    pass


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_dt(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def assert_demo_url(url: str) -> None:
    """Seeding is destructive. Allow SQLite or a database whose name says demo/eval/test."""
    low = url.lower()
    if low.startswith("sqlite"):
        return
    if any(tag in low.rsplit("/", 1)[-1] for tag in ("demo", "eval", "test")):
        return
    raise RefusedNonDemoDatabase(f"refusing to seed non-demo database: {url.split('@')[-1]}")


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False, "timeout": 30}}
        if ":memory:" in url or url in ("sqlite://", "sqlite:///"):
            kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _rec):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

        return engine
    return create_engine(url)


def create_all(engine: Engine) -> None:
    metadata.create_all(engine)


def drop_all(engine: Engine) -> None:
    metadata.drop_all(engine)


def fixture_hash(engine: Engine) -> str:
    """Stable hash of model-visible fixture tables (excludes operators/tokens and run state)."""
    h = hashlib.sha256()
    with engine.connect() as conn:
        for t in FIXTURE_TABLES:
            cols = [c.name for c in t.columns if c.name != "id"]
            rows = [tuple(r) for r in conn.execute(select(*[t.c[c] for c in cols])).all()]
            h.update(json.dumps([t.name, cols, sorted(map(list, rows), key=str)], sort_keys=True, default=str).encode())
    return h.hexdigest()
