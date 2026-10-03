"""The public replay is a published artifact: it must stay honest, safe and in step with the real event schema."""
import json
import re
from pathlib import Path

from casework.contracts.events import EVENT_TYPES

REC = json.loads((Path(__file__).resolve().parents[2] / "apps/web/public/replays/maya-run.json").read_text(encoding="utf-8"))


def test_recording_is_labelled_synthetic_and_rule_based():
    m = REC["meta"]
    assert "fake" in m["provider"] and "synthetic" in m["data"] and "rule-based" in m["note"]


def test_recording_never_contains_secrets():
    text = json.dumps(REC)
    assert not re.search(r"tok_[A-Za-z0-9_\-]{8,}", text) and "sk-ant-" not in text and "gsk_" not in text
    write = [e for e in REC["events"] if e["type"] == "tool_requested" and e["payload"]["tool"] == "issue_credit"][0]
    assert write["payload"]["args"]["approval_token"] == "[redacted]"


def test_recording_is_a_complete_ordered_real_run():
    ev = REC["events"]
    assert [e["sequence"] for e in ev] == list(range(1, len(ev) + 1))
    assert {e["type"] for e in ev} <= set(EVENT_TYPES)
    assert ev[0]["type"] == "run_started" and ev[-1]["type"] == "run_completed"
    run = REC["run"]
    assert run["status"] == "completed" and [e["type"] for e in run["executed"]] == ["issue_credit"]
    assert [r["type"] for r in run["rejected"]] == ["send_customer_message"]
    assert run["decision"]["verified"] is True and run["objections"] and all(o["resolved"] for o in run["objections"])


def test_parallel_claim_is_only_possible_because_the_events_really_overlap():
    span = {}
    for e in REC["events"]:
        if e["type"] in ("node_started", "node_completed"):
            span.setdefault(e["node"], {})[e["type"]] = e["sequence"]
    a, b = span["investigate"], span["policy_research"]
    assert a["node_started"] < b["node_completed"] and b["node_started"] < a["node_completed"]
    s, r = span["skeptic"], span["resolve"]
    assert not (s["node_started"] < r["node_completed"] and r["node_started"] < s["node_completed"])
