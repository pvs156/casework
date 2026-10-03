"""Local demo authentication: bearer tokens seeded by `seed-demo` (hashed in the DB, plaintext in a git-ignored file)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy import select

from ..store import schema as s


@dataclass(frozen=True)
class Operator:
    operator_id: str
    role: str
    display_name: str


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def current_operator(request: Request) -> Operator:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise error(401, "unauthenticated", "A demo session token is required.")
    token = header.split(" ", 1)[1].strip()
    digest = hashlib.sha256(token.encode()).hexdigest()
    with request.app.state.engine.connect() as c:
        row = c.execute(select(s.operators).where(s.operators.c.token_hash == digest)).first()
    if row is None:
        raise error(401, "unauthenticated", "The session token is not valid.")
    return Operator(row.operator_id, row.role, row.display_name)


def demo_credentials(request: Request, role: str) -> dict:
    settings = request.app.state.settings
    if not settings.demo_mode:
        raise error(404, "not_found", "Demo login is disabled.")
    op_id = {"support_operator": "operator_demo", "support_lead": "lead_demo"}.get(role)
    if op_id is None:
        raise error(400, "invalid_argument", "role must be support_operator or support_lead")
    try:
        creds = json.loads(settings.credentials_file.read_text())
    except FileNotFoundError:
        raise error(503, "unavailable", "Demo credentials are missing. Run `python -m casework.cli seed-demo`.") from None
    return {"token": creds[op_id], "operator_id": op_id, "role": role}
