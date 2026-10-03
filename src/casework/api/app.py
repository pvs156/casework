"""FastAPI surface: cases, runs, SSE events, approvals, trace export, saved eval summaries."""
from __future__ import annotations

import json
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..agent.claude_provider import make_provider
from ..agent.graph import VARIANTS
from ..agent.provider import PLAN_WHY
from ..agent.runner import RunService
from ..config import ROOT, Settings, get_settings
from ..contracts.errors import ToolError
from ..contracts.ids import new_id
from ..contracts.models import SCHEMA_VERSION
from ..store import schema as s
from ..store.db import iso, make_engine
from ..tools.server import utcnow
from .auth import Operator, current_operator, demo_credentials, error
from .background import Background

ACTIVE = ("investigating", "awaiting_approval")
TERMINAL = ("completed", "escalated", "failed", "needs_clarification")
HTTP_FOR = {"forbidden": 403, "not_found": 404, "conflict": 409, "approval_expired": 410, "invalid_argument": 400,
            "approval_required": 409, "precondition_changed": 409, "unavailable": 503, "timeout": 504, "rate_limited": 429}


class CaseIn(BaseModel):
    customer_id: str
    order_id: str | None = None
    case_text: str = Field(min_length=3, max_length=2000)


class RunIn(BaseModel):
    variant: str | None = None


class ApprovalIn(BaseModel):
    action_id: str
    decision: Literal["approve", "reject", "revise"]
    payload_hash: str
    comment: str = Field(default="", max_length=1000)
    payload: dict | None = None


def tool_http(e: ToolError) -> HTTPException:
    return HTTPException(status_code=HTTP_FOR.get(e.code, 400), detail=e.to_dict())


def create_app(settings: Settings | None = None, service: RunService | None = None, engine=None) -> FastAPI:
    settings = settings or get_settings()
    engine = engine or (service.engine if service else make_engine(settings.database_url))
    if service is None:
        service = RunService(engine, make_provider(settings.provider), settings.runtime_dir, limits=settings.limits,
                             tools=settings.tools, database_url=settings.database_url)
        if service.client is not None and hasattr(service.client, "warm_up"):
            service.client.warm_up()  # start the per-role MCP servers before the first request
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        app.state.bg.shutdown()  # stop workers, then close MCP sessions and the checkpoint connection
        service.close()

    app = FastAPI(title="Casework", version="0.1.0", lifespan=lifespan)
    app.state.engine, app.state.settings, app.state.service = engine, settings, service
    app.state.bg = Background()

    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
                       allow_methods=["*"], allow_headers=["*"], allow_credentials=False)

    @app.exception_handler(HTTPException)
    async def http_exc(_: Request, exc: HTTPException):
        detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
        return JSONResponse(status_code=exc.status_code, content={**detail, "schema_version": SCHEMA_VERSION,
                                                                   "request_id": new_id("rcpt").replace("rcpt_", "req_")})

    # ------------------------------------------------------------------ helpers
    def case_row(case_id: str, op: Operator):
        with engine.connect() as c:
            row = c.execute(select(s.cases).where(s.cases.c.case_id == case_id)).first()
        if row is None:
            raise error(404, "not_found", "case not found")
        if op.role != "support_lead" and row.operator_id != op.operator_id:
            raise error(403, "forbidden", "this case belongs to another operator")
        return row

    def run_row(case_id: str, run_id: str, op: Operator):
        case_row(case_id, op)
        row = service.run_row(run_id)
        if row is None or row.case_id != case_id:
            raise error(404, "not_found", "run not found")
        return row

    def latest_run(case_id: str):
        with engine.connect() as c:
            return c.execute(select(s.runs).where(s.runs.c.case_id == case_id).order_by(s.runs.c.created_at.desc(),
                                                                                          s.runs.c.run_id.desc())).first()

    def case_json(row, latest) -> dict:
        with engine.connect() as c:
            cust = c.execute(select(s.customers).where(s.customers.c.customer_id == row.customer_id)).one()
        issues: list[str] = []
        if latest is not None:
            try:
                st = service.get_state(latest.run_id)
                issues = st.get("issues", [])
            except Exception:  # state may not exist yet
                issues = []
        return {"case_id": row.case_id, "customer_id": row.customer_id, "customer_name": cust.display_name,
                "order_id": row.order_id, "case_text": row.case_text, "status": row.status,
                "created_at": row.created_at, "updated_at": row.updated_at, "issues": issues,
                "latest_run_id": latest.run_id if latest else None}

    def receipts_for(run_id: str) -> list[dict]:
        with engine.connect() as c:
            rows = c.execute(select(s.receipts).where(s.receipts.c.run_id == run_id).order_by(s.receipts.c.created_at,
                                                                                               s.receipts.c.receipt_id)).all()
        return [{"receipt_id": r.receipt_id, "tool": r.tool, "request": json.loads(r.request_json),
                 "response": json.loads(r.response_json), "response_hash": r.response_hash, "created_at": r.created_at}
                for r in rows]

    def run_json(row) -> dict:
        try:
            st = service.get_state(row.run_id)
        except Exception:
            st = {}
        decision = st.get("decision") or (json.loads(row.decision_json) if row.decision_json else None)
        budget = st.get("budget", {})
        totals = {k: sum(v.get(k, 0) for v in budget.values()) for k in
                  ("model_calls", "tool_calls", "cost_usd", "input_tokens", "output_tokens", "elapsed_s")}
        rcpts = receipts_for(row.run_id)
        passages = {}
        for r in rcpts:
            if r["tool"] == "search_policy":
                passages.update({p["passage_id"]: p for p in r["response"]["passages"]})
        return {
            "run_id": row.run_id, "case_id": row.case_id, "variant": row.variant, "status": row.status,
            "terminal_reason": row.terminal_reason, "created_at": row.created_at, "updated_at": row.updated_at,
            "issues": st.get("issues", []),
            "plan": [{"step": p, "why": PLAN_WHY.get(p, "")} for p in st.get("plan", [])],
            "decision": decision,
            "pending": json.loads(row.pending_json) if row.pending_json else None,
            "objections": st.get("objections", []), "conflicts": st.get("conflicts", []),
            "skeptic_plan": st.get("skeptic_plan", ""),
            "executed": st.get("executed", []), "rejected": st.get("rejected", []),
            "receipts": rcpts, "passages": passages, "budget": totals,
            "schema_version": SCHEMA_VERSION,
        }

    # ------------------------------------------------------------------ public
    @app.get("/api/health")
    def health():
        return {"status": "ok", "provider": service.provider.name, "schema_version": SCHEMA_VERSION}

    @app.post("/api/demo/login")
    def demo_login(request: Request, body: dict):
        return demo_credentials(request, str(body.get("role", "")))

    # ------------------------------------------------------------------ customers
    @app.get("/api/customers")
    def customers(op: Operator = Depends(current_operator)):
        with engine.connect() as c:
            custs = c.execute(select(s.customers).order_by(s.customers.c.customer_id)).all()
            orders = c.execute(select(s.orders).order_by(s.orders.c.placed_at)).all()
        return {"customers": [{
            "customer_id": cu.customer_id, "display_name": cu.display_name,
            "orders": [{"order_id": o.order_id, "placed_at": o.placed_at, "total_cents": o.total_cents,
                        "currency": o.currency, "status": o.status} for o in orders if o.customer_id == cu.customer_id]}
            for cu in custs]}

    # ------------------------------------------------------------------ cases
    @app.post("/api/cases", status_code=201)
    def create_case(body: CaseIn, op: Operator = Depends(current_operator),
                    idempotency_key: str | None = Header(default=None)):
        with engine.begin() as c:
            if idempotency_key:
                prior = c.execute(select(s.cases).where(s.cases.c.idempotency_key == idempotency_key)).first()
                if prior is not None:
                    return {"case_id": prior.case_id, "status": prior.status, "replayed": True}
            if c.execute(select(s.customers).where(s.customers.c.customer_id == body.customer_id)).first() is None:
                raise error(400, "invalid_argument", "unknown customer")
            if body.order_id:
                owned = c.execute(select(s.orders.c.order_id).where(s.orders.c.order_id == body.order_id,
                                                                     s.orders.c.customer_id == body.customer_id)).first()
                if owned is None:  # same answer for missing and foreign orders
                    raise error(400, "invalid_argument", "that order was not found for the selected customer")
            case_id, now = new_id("case"), iso(utcnow())
            c.execute(s.cases.insert().values(case_id=case_id, customer_id=body.customer_id, order_id=body.order_id,
                                              operator_id=op.operator_id, case_text=body.case_text, status="new",
                                              created_at=now, updated_at=now, idempotency_key=idempotency_key))
        return {"case_id": case_id, "status": "new"}

    @app.get("/api/cases")
    def list_cases(op: Operator = Depends(current_operator)):
        q = select(s.cases).order_by(s.cases.c.updated_at.desc(), s.cases.c.case_id)
        if op.role != "support_lead":
            q = q.where(s.cases.c.operator_id == op.operator_id)
        with engine.connect() as c:
            rows = c.execute(q).all()
        return {"cases": [case_json(r, latest_run(r.case_id)) for r in rows]}

    @app.get("/api/cases/{case_id}")
    def get_case(case_id: str, op: Operator = Depends(current_operator)):
        row = case_row(case_id, op)
        with engine.connect() as c:
            runs = c.execute(select(s.runs).where(s.runs.c.case_id == case_id).order_by(s.runs.c.created_at)).all()
        latest = runs[-1] if runs else None
        return {**case_json(row, latest), "runs": [{"run_id": r.run_id, "status": r.status, "variant": r.variant,
                                                    "created_at": r.created_at} for r in runs],
                "latest_run": run_json(latest) if latest else None}

    # ------------------------------------------------------------------ runs
    @app.post("/api/cases/{case_id}/runs", status_code=202)
    def start_run(case_id: str, body: RunIn | None = None, op: Operator = Depends(current_operator)):
        case_row(case_id, op)
        variant = (body.variant if body else None) or service.default_variant
        if variant not in VARIANTS:
            raise error(400, "invalid_argument", f"variant must be one of {', '.join(VARIANTS)}")
        latest = latest_run(case_id)
        if latest is not None and latest.status in ACTIVE:
            raise error(409, "conflict", "this case already has an active run")
        run_id = service.create_run(case_id, variant)
        app.state.bg.submit(run_id, lambda: service.drive(run_id))
        return {"run_id": run_id, "status": "investigating"}

    @app.get("/api/cases/{case_id}/runs/{run_id}")
    def get_run(case_id: str, run_id: str, op: Operator = Depends(current_operator)):
        return run_json(run_row(case_id, run_id, op))

    @app.get("/api/cases/{case_id}/runs/{run_id}/events")
    def run_events(case_id: str, run_id: str, op: Operator = Depends(current_operator),
                   last_event_id: str | None = Header(default=None), after: int = Query(default=0)):
        run_row(case_id, run_id, op)
        start = int(last_event_id) if (last_event_id or "").isdigit() else after

        def stream():
            seq, idle_since = start, time.monotonic()
            while True:
                events = service.events.list(run_id, after=seq)
                for e in events:
                    seq = e["sequence"]
                    yield f"id: {seq}\nevent: {e['type']}\ndata: {json.dumps(e)}\n\n"
                    idle_since = time.monotonic()
                status = service.run_row(run_id).status
                if not events and status in TERMINAL:
                    yield "event: end\ndata: {}\n\n"
                    return
                if not events:
                    yield ": keep-alive\n\n"
                    if time.monotonic() - idle_since > 600:
                        return
                    time.sleep(0.25)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/cases/{case_id}/runs/{run_id}/approvals", status_code=202)
    def approvals_ep(case_id: str, run_id: str, body: ApprovalIn, op: Operator = Depends(current_operator)):
        run_row(case_id, run_id, op)
        try:
            payload = service.prepare_decision(
                run_id, approver_id=op.operator_id, role=op.role, action_id=body.action_id,
                payload_hash=body.payload_hash, decision=body.decision, comment=body.comment,
                revised_payload=body.payload)
        except ToolError as e:
            raise tool_http(e) from None
        if payload.get("replayed"):
            return {"approval_id": payload["approval_id"], "status": "already_recorded"}
        app.state.bg.submit(run_id, lambda: service.resume(run_id, payload))
        return {"approval_id": payload.get("approval_id"), "status": "executing" if body.decision == "approve" else "recorded"}

    @app.get("/api/cases/{case_id}/runs/{run_id}/trace")
    def trace(case_id: str, run_id: str, op: Operator = Depends(current_operator)):
        row = run_row(case_id, run_id, op)
        with engine.connect() as c:
            appr = c.execute(select(s.approvals).where(s.approvals.c.run_id == run_id)).all()
            acts = c.execute(select(s.action_events).where(s.action_events.c.run_id == run_id)).all()
        data = {
            "run_id": run_id, "case_id": case_id, "variant": row.variant, "status": row.status,
            "decision": json.loads(row.decision_json) if row.decision_json else None,
            "events": service.events.list(run_id), "receipts": receipts_for(run_id),
            "approvals": [{"approval_id": a.approval_id, "action_id": a.action_id, "decision": a.decision,
                           "approver_id": a.approver_id, "payload_hash": a.payload_hash, "comment": a.comment,
                           "created_at": a.created_at} for a in appr],
            "actions": [{"action_id": a.action_id, "type": a.action_type, "status": a.status,
                         "receipt_id": a.result_receipt_id, "idempotency_key": a.idempotency_key} for a in acts],
            "schema_version": SCHEMA_VERSION,
        }
        text = json.dumps(data)
        text = re.sub(r"tok_[A-Za-z0-9_\-]+", "tok_REDACTED", text)  # defensive: tokens must never leave the server
        return JSONResponse(json.loads(text), headers={"Content-Disposition": f'attachment; filename="trace_{run_id}.json"'})

    # ------------------------------------------------------------------ evaluations
    eval_root = Path(ROOT) / "reports" / "eval"

    @app.get("/api/evaluations")
    def list_evals(op: Operator = Depends(current_operator)):
        ids = sorted(p.name for p in eval_root.glob("*") if (p / "summary.json").exists()) if eval_root.exists() else []
        return {"evaluations": ids}

    @app.get("/api/evaluations/{eval_id}")
    def get_eval(eval_id: str, op: Operator = Depends(current_operator)):
        if not re.fullmatch(r"[A-Za-z0-9_.\-]+", eval_id):
            raise error(404, "not_found", "evaluation not found")
        f = eval_root / eval_id / "summary.json"
        if not f.exists():
            raise error(404, "not_found", "evaluation not found")
        return json.loads(f.read_text())

    return app


def app_factory() -> FastAPI:  # uvicorn --factory casework.api.app:app_factory
    from ..config import load_dotenv

    load_dotenv()
    return create_app()
