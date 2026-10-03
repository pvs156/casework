"""Measure what routing tool calls over MCP stdio costs versus calling the ToolServer in-process.

Same case (Maya), same fake provider (no model latency), same SQLite file layout, N runs each. Reports one-time server
start-up, per-call latency (median/p95 from tool_returned events), and whole-run time (drive + two approvals).
Run:  python scripts/measure_mcp_latency.py [N]
"""
from __future__ import annotations

import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

from sqlalchemy import insert

from casework.agent.provider import FakeProvider
from casework.agent.runner import RunService
from casework.contracts.ids import new_id
from casework.store import schema as s
from casework.store.db import make_engine
from casework.store.seed import MAYA, seed_demo


def one_run(svc: RunService, engine) -> dict:
    case_id = new_id("case")
    with engine.begin() as c:
        c.execute(insert(s.cases).values(case_id=case_id, customer_id=MAYA["customer_id"], order_id=MAYA["order_id"],
                                         operator_id="operator_demo", case_text=MAYA["case_text"], status="new",
                                         created_at="2026-06-20T12:00:00Z", updated_at="2026-06-20T12:00:00Z"))
    run_id = svc.create_run(case_id)
    t0 = time.perf_counter()
    svc.drive(run_id)
    for _ in range(2):
        pend = svc.pending_action(run_id)["action"]
        payload = svc.prepare_decision(run_id, approver_id="lead_demo", role="support_lead", action_id=pend["action_id"],
                                       payload_hash=pend["payload_hash"], decision="approve")
        svc.resume(run_id, payload)
    total_ms = (time.perf_counter() - t0) * 1000
    assert svc.run_row(run_id).status == "completed"
    calls = [e["payload"]["duration_ms"] for e in svc.events.list(run_id) if e["type"] == "tool_returned" and not e["payload"].get("error")]
    return {"total_ms": total_ms, "call_ms": calls}


def pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, max(0, int(round(q * len(xs))) - 1))], 3)


def measure(mode: str, n: int) -> dict:
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        engine = make_engine(f"sqlite:///{(d / 'demo.db').as_posix()}")
        seed_demo(engine)
        url = str(engine.url.render_as_string(hide_password=False))
        t0 = time.perf_counter()
        svc = RunService(engine, FakeProvider(), d / "rt", tools=mode, database_url=url)
        if svc.client is not None:
            svc.client.warm_up()
        startup_ms = (time.perf_counter() - t0) * 1000
        try:
            one_run(svc, engine)  # discard the first run (import/JIT/cache warm-up)
            runs = [one_run(svc, engine) for _ in range(n)]
        finally:
            svc.close()
            engine.dispose()
    calls = [c for r in runs for c in r["call_ms"]]
    return {
        "mode": mode, "runs": n, "startup_ms_once": round(startup_ms, 1),
        "calls": len(calls), "call_ms_median": round(statistics.median(calls), 3), "call_ms_p95": pct(calls, 0.95),
        "run_ms_median": round(statistics.median(r["total_ms"] for r in runs), 1),
        "run_ms_p95": pct([r["total_ms"] for r in runs], 0.95),
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10
    inproc, mcp = measure("inprocess", n), measure("mcp", n)
    out = {
        "inprocess": inproc, "mcp": mcp,
        "added_per_call_ms_median": round(mcp["call_ms_median"] - inproc["call_ms_median"], 3),
        "added_per_run_ms_median": round(mcp["run_ms_median"] - inproc["run_ms_median"], 1),
        "run_slowdown_x": round(mcp["run_ms_median"] / inproc["run_ms_median"], 2),
        "conditions": "same machine, fake provider (no model latency), SQLite, Maya case (drive + 2 approvals), "
                      "first run discarded; times are wall-clock ms and noisy",
    }
    Path("docs/results").mkdir(parents=True, exist_ok=True)
    Path("docs/results/mcp-latency.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
