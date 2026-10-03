"""Settings and the frozen demo clock."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEMO_NOW = datetime(2026, 6, 20, 12, 0, 0, tzinfo=timezone.utc)


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Limits:
    max_model_calls: int = 12
    max_tool_calls: int = 20
    max_skeptic_rounds: int = 1
    max_repairs: int = 1
    max_wall_seconds: float = 90.0
    max_spend_usd: float = 0.50


def _limits() -> Limits:
    return Limits(
        max_model_calls=int(_env("CASEWORK_MAX_MODEL_CALLS", "12")),
        max_tool_calls=int(_env("CASEWORK_MAX_TOOL_CALLS", "20")),
        max_wall_seconds=float(_env("CASEWORK_MAX_WALL_SECONDS", "90")),
        max_spend_usd=float(_env("CASEWORK_MAX_SPEND_USD", "0.50")),
    )


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: _env("DATABASE_URL", f"sqlite:///{(ROOT / 'data' / 'casework_demo.db').as_posix()}")
    )
    runtime_dir: Path = field(
        default_factory=lambda: Path(_env("CASEWORK_RUNTIME_DIR", str(ROOT / "data" / "runtime")))
    )
    provider: str = field(default_factory=lambda: _env("CASEWORK_PROVIDER", "fake"))
    model: str = field(default_factory=lambda: _env("CASEWORK_MODEL", "claude-sonnet-5-5"))
    tools: str = field(default_factory=lambda: _env("CASEWORK_TOOLS", "mcp"))
    demo_mode: bool = field(default_factory=lambda: _env("CASEWORK_DEMO_MODE", "1") == "1")
    credentials_file: Path = field(
        default_factory=lambda: Path(_env("CASEWORK_CREDENTIALS_FILE", str(ROOT / "data" / ".demo_credentials.json")))
    )
    limits: Limits = field(default_factory=_limits)


def get_settings() -> Settings:
    return Settings()


def now() -> datetime:
    """Frozen demo clock. Components accept their own clock so tests/eval can override it."""
    return DEMO_NOW
