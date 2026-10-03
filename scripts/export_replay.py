"""Record one real Maya run (events + final run state) for the public, backend-free replay at /replay.

Uses the real graph, tools, verifier and approval flow with the deterministic fake provider, so the recording is honest
about what it is: the workflow's behaviour on synthetic data, not a model's judgement. Run:
    python scripts/export_replay.py
Writes apps/web/public/replays/maya-run.json
"""
from __future__ import annotations

import json
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from casework.agent.provider import FakeProvider
from casework.agent.runner import RunService
from casework.api.app import create_app
from casework.config import Settings
from casework.store.db import make_engine
from casework.store.seed import seed_demo

OUT = Path("apps/web/public/replays/maya-run.json")


def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        d = Path(d)
        engine = make_engine(f"sqlite:///{(d / 'demo.db').as_posix()}")
        creds = d / "creds.json"
        seed_demo(engine, credentials_file=creds)
        settings = Settings(database_url=str(engine.url), runtime_dir=d / "rt", credentials_file=creds)
        svc = RunService(engine, FakeProvider(), d / "rt", sleep=lambda _: None)
        app = create_app(settings, svc)
        client = TestClient(app)
        hdr = {r: {"Authorization": f"Bearer {client.post('/api/demo/login', json={'role': r}).json()['token']}"}
               for r in ("support_operator", "support_lead")}
        run_id = client.post("/api/cases/case_maya_001/runs", headers=hdr["support_operator"]).json()["run_id"]
        app.state.bg.wait_idle()
        base = f"/api/cases/case_maya_001/runs/{run_id}"
        for decision, comment in (("approve", "Reviewed policy and amount"), ("reject", "Will email the customer manually")):
            act = client.get(base, headers=hdr["support_lead"]).json()["pending"]["action"]
            client.post(f"{base}/approvals", headers=hdr["support_lead"],
                        json={"action_id": act["action_id"], "decision": decision, "payload_hash": act["payload_hash"], "comment": comment})
            app.state.bg.wait_idle()
        run = client.get(base, headers=hdr["support_lead"]).json()
        events = svc.events.list(run_id)
        svc.close()
        app.state.bg.shutdown()
        engine.dispose()
    text = json.dumps({"events": events, "run": run})
    assert not re.search(r"tok_[A-Za-z0-9_\-]{8,}", text), "approval token leaked into the recording"
    out = {
        "meta": {
            "title": "Recorded run: Maya Chen, late delivery + pending authorization",
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "provider": "fake (deterministic rule-based provider)",
            "data": "synthetic; no real customers, merchants or payments",
            "note": "A real run of the Casework graph, tools, verifier and approval flow. The agents here are rule-based, so "
                    "this shows the workflow, not a language model's judgement.",
        },
        "run": run, "events": events,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {OUT} ({len(events)} events, status {run['status']})")


if __name__ == "__main__":
    main()
