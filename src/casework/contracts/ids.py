from __future__ import annotations

import secrets

PREFIXES = (
    "case", "run", "cus", "ord", "pay", "ship", "ticket", "pol", "rcpt", "act", "appr",
    "note", "credit", "refund", "msg",
)


def new_id(prefix: str) -> str:
    if prefix not in PREFIXES:
        raise ValueError(f"unknown id prefix: {prefix}")
    return f"{prefix}_{secrets.token_hex(6)}"
