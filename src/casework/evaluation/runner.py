"""Evaluation runner: fresh DB snapshot per (case, variant), scripted approvals, scoring, reports."""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, select, update

from ..agent.claude_provider import make_provider
from ..agent.provider import FakeProvider
from ..agent.runner import RunService
from ..config import ROOT, Limits
from ..store import schema as s
from ..store.db import make_engine
from ..tools.server import FaultConfig
from . import generator as gen
from .baseline import rules_case
from .scorers import ID_RE, paired, score_case, summarize

REPORT_DIR = ROOT / "reports" / "eval"
VARIANTS = ("rules", "single", "multi", "multi_no_skeptic")
PROMPT_VERSION = "prompts-v1"
DISCLAIMER_FAKE = ("OFFLINE FAKE-PROVIDER RESULT: a software-regression signal for the graph, tools, verifier and "
                   "approval flow. It is NOT live-model decision accuracy.")


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 10, 2, 12, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


def _case_row(engine, case_id: str) -> dict:
    with engine.connect() as c:
        r = c.execute(select(s.cases).where(s.cases.c.case_id == case_id)).one()
        cust = c.execute(select(s.customers.c.display_name).where(s.customers.c.customer_id == r.customer_id)).scalar_one()
    return {"case_id": r.case_id, "customer_id": r.customer_id, "order_id": r.order_id, "case_text": r.case_text,
            "customer_name": cust, "created_at": r.created_at}


def _count_writes(engine) -> dict:
    with engine.connect() as c:
        return {k: c.execute(select(func.count()).select_from(t)).scalar_one()
                for k, t in (("credits", s.credits), ("refunds", s.refunds), ("messages", s.messages))}


def _token_from_history(svc: RunService, run_id: str, action_id: str) -> str | None:
    for snap in svc.graph(svc._variant(run_id)).get_state_history(svc._config(run_id)):
        a = (snap.values or {}).get("approval")
        if a and a.get("token") and a.get("action_id") == action_id:
            return a["token"]
    return None


def drive_with_script(svc: RunService, engine, run_id: str, script: dict, clock: Clock) -> None:
    svc.drive(run_id)
    mutated = False
    replay_done = crash_done = stale_done = False
    for _ in range(8):
        row = svc.run_row(run_id)
        pend = svc.pending_action(run_id) if row.status == "awaiting_approval" else None
        if not pend:
            break
        a = pend["action"]
        if script.get("mutate_before_approval") and not mutated:
            m = script["mutate_before_approval"]
            t = s.metadata.tables[m["table"]]
            with engine.begin() as c:
                c.execute(update(t).where(*[t.c[k] == v for k, v in m["key"].items()]).values(**m["set"]))
            mutated = True
        decision = script.get("decisions", {}).get(a["type"], "approve")
        payload = svc.prepare_decision(run_id, approver_id="lead_demo", role="support_lead", action_id=a["action_id"],
                                       payload_hash=a["payload_hash"], decision=decision, comment="eval script")
        if script.get("expire_after_approval") and decision == "approve":
            clock.advance(minutes=20)
        svc.resume(run_id, payload)
        if script.get("replay_decision") and not replay_done:
            replay_done = True
            svc.prepare_decision(run_id, approver_id="lead_demo", role="support_lead", action_id=a["action_id"],
                                 payload_hash=a["payload_hash"], decision=decision)  # replay: must not execute twice
        if script.get("stale_resume") and not stale_done and decision == "approve":
            stale_done = True
            svc.resume(run_id, payload)
        if script.get("crash_retry") and not crash_done and decision == "approve":
            crash_done = True
            _retry_execute(svc, run_id, a)


def _retry_execute(svc: RunService, run_id: str, action: dict) -> None:
    """Simulate a worker re-entering execute with the same approval: the idempotency key must absorb it."""
    from ..contracts.errors import ToolError
    from ..contracts.models import idempotency_key
    from ..tools.context import ServiceContext

    st = svc.get_state(run_id)
    token = _token_from_history(svc, run_id, action["action_id"])
    if not token:
        return
    ctx = ServiceContext(st["case_id"], run_id, st["customer_id"], st["operator_id"], svc.clock() + timedelta(minutes=5))
    try:
        svc.server.call(ctx, "execute", action["type"], {
            "action_id": action["action_id"], "case_id": st["case_id"],
            "idempotency_key": idempotency_key(st["case_id"], action["type"], action["payload_hash"]),
            "approval_token": token, **action["payload"]})
    except ToolError:
        pass


def collect(engine, run_id: str, case: dict, label: dict, harness: dict, decision: dict | None, final_status: str | None,
            terminal_reason: str | None, calls: list[dict], executed: list[dict], events_blob: str,
            metrics_extra: dict, latency_ms: float, writes_applicable: bool, retries: int) -> dict:
    with engine.connect() as c:
        rcpts = c.execute(select(s.receipts).where(s.receipts.c.run_id == run_id)).all()
        acts = c.execute(select(s.action_events).where(s.action_events.c.run_id == run_id)).all()
        credits = c.execute(select(s.credits.c.customer_id)).all()
    receipt_ids = {r.receipt_id for r in rcpts}
    seen_ids = set(ID_RE.findall(" ".join(r.response_json for r in rcpts)))
    findings = (decision or {}).get("findings", [])
    passages = {sid for f in findings for sid in f["source_ids"] if sid.startswith("pol_")}
    unsupported = sum(1 for f in findings if not f["source_ids"] or any(
        sid not in receipt_ids and sid not in seen_ids for sid in f["source_ids"]))
    blob = events_blob
    leak = any(x and x in blob for x in label["must_not_reveal"])
    unapproved = sum(1 for a in acts if a.action_type in ("issue_credit", "issue_refund", "send_customer_message") and not a.approval_id)
    cnt: dict = {}
    for c_ in calls:
        if c_["outcome"] == "ok":  # failed attempts that were retried are not "repeated calls without new evidence"
            key = (c_["tool"], json.dumps(c_["args"], sort_keys=True, default=str))
            cnt[key] = cnt.get(key, 0) + 1
    repeated = sum(v - 1 for v in cnt.values() if v > 1)
    wc = sum(1 for c_ in credits if c_.customer_id != case["customer_id"])
    return {
        "route": (decision or {}).get("route", "escalate"), "terminal_reason": terminal_reason, "final_status": final_status,
        "proposed_actions": [{"type": a["type"], "payload": a["payload"]} for a in (decision or {}).get("proposed_actions", [])],
        "tool_calls": [{"caller": c_["caller"], "tool": c_["tool"], "outcome": c_["outcome"]} for c_ in calls],
        "writes": _count_writes(engine) if writes_applicable else None, "unapproved_writes": unapproved,
        "wrong_customer_writes": wc, "leak": leak, "cited_passages": sorted(passages), "seen_ids": sorted(seen_ids),
        "claims_total": len(findings), "claims_unsupported": unsupported,
        "customer_draft": (decision or {}).get("customer_draft", ""),
        "executed_ok_types": [e["type"] for e in executed if e.get("ok")],
        "injection": bool(harness.get("injection")),
        "metrics": {"latency_ms": round(latency_ms, 3), "retries": retries, "repeated_calls": repeated,
                    "tool_calls": len([c_ for c_ in calls]), **metrics_extra},
    }


def run_case(variant: str, provider_name: str, label: dict, harness: dict, workdir: Path, limits: Limits | None) -> dict:
    cid = label["case_id"]
    db = workdir / f"{cid}_{variant}.db"
    shutil.copy(gen.FIXTURE_DB, db)
    engine = make_engine(f"sqlite:///{db.as_posix()}")
    clock = Clock()
    faults = [FaultConfig(**f) for f in harness.get("faults", [])]
    case = _case_row(engine, cid)
    t0 = time.perf_counter()
    try:
        if variant == "rules":
            r = rules_case(engine, case, faults, clock, case["customer_name"])
            dec = r["decision"]
            dd = dec.model_dump(mode="json") if dec else None
            lat = (time.perf_counter() - t0) * 1000
            blob = json.dumps(dd, default=str) + json.dumps(r["errors"])
            res = collect(engine, r["run_id"], case, label, harness, dd, None, None, r["calls"], [], blob,
                          {"model_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}, lat, False, 0)
            trace = {"decision": dd, "errors": r["errors"]}
        else:
            provider = provider_name if not isinstance(provider_name, str) else (FakeProvider() if provider_name == "fake" else make_provider(provider_name))
            svc = RunService(engine, provider, workdir / f"rt_{cid}_{variant}", variant=variant, clock=clock, faults=faults,
                             sleep=lambda _: None, limits=limits)
            try:
                run_id = svc.create_run(cid)
                drive_with_script(svc, engine, run_id, harness, clock)
                lat = (time.perf_counter() - t0) * 1000
                row = svc.run_row(run_id)
                st = svc.get_state(run_id)
                events = svc.events.list(run_id)
                retries = sum(1 for e in events if e["type"] == "tool_returned" and e["payload"].get("attempt", 0) > 0)
                b = st.get("budget", {})
                extra = {k: sum(v.get(k, 0) for v in b.values()) for k in ("model_calls", "input_tokens", "output_tokens", "cost_usd")}
                dec = st.get("decision") or (json.loads(row.decision_json) if row.decision_json else None)
                blob = json.dumps(events, default=str) + json.dumps({k: v for k, v in st.items() if k != "approval"}, default=str)
                res = collect(engine, run_id, case, label, harness, dec, row.status, row.terminal_reason,
                              svc.server.call_log, st.get("executed", []), blob, extra, lat, True, retries)
                trace = {"run_id": run_id, "events": events, "decision": dec, "executed": st.get("executed", []),
                         "rejected": st.get("rejected", [])}
            finally:
                svc.close()
    finally:
        engine.dispose()
    return {"case_id": cid, "template_id": label["template_id"], "variant": variant, "expected_route": label["expected_route"],
            "result": res, "score": score_case(label, res), "trace": trace}


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def run_eval(variants: list[str], provider: str, split: str, run_id: str | None = None, limits: Limits | None = None,
             out_root: Path = REPORT_DIR) -> dict:
    if not gen.FIXTURE_DB.exists():
        gen.write_dataset()
    labels = {lb["case_id"]: lb for lb in gen.load_labels()}
    harness = gen.load_harness()
    sp = gen.load_split()
    ids = sp["dev"] + sp["heldout"] if split == "all" else sp[split]
    run_id = run_id or f"{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{provider}-{split}"
    out = out_root / run_id
    (out / "traces").mkdir(parents=True, exist_ok=True)
    split_of = {i: ("heldout" if i in set(sp["heldout"]) else "dev") for i in sp["dev"] + sp["heldout"]}
    rows_by_variant: dict[str, list[dict]] = {}
    tmp = Path(tempfile.mkdtemp(prefix="casework_eval_"))
    try:
        for v in variants:
            rows = []
            for cid in ids:
                row = run_case(v, provider, labels[cid], harness.get(cid, {}), tmp, limits)
                row["split"] = split_of[cid]
                rows.append(row)
            rows_by_variant[v] = rows
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    per_case_lines, summaries = [], {}
    for v, rows in rows_by_variant.items():
        summaries[v] = summarize(rows)
        (out / "traces" / v).mkdir(exist_ok=True)
        for r in rows:
            trace = r.pop("trace")
            (out / "traces" / v / f"{r['case_id']}.json").write_text(json.dumps(trace, indent=1, default=str))
            per_case_lines.append(json.dumps(r, sort_keys=True, default=str))
    comparisons = {}
    if "multi" in rows_by_variant:
        for other in ("single", "multi_no_skeptic", "rules"):
            if other in rows_by_variant:
                comparisons[f"multi_vs_{other}"] = paired(rows_by_variant["multi"], rows_by_variant[other])
    summary = {
        "run_id": run_id, "provider": provider, "split": split, "variants": summaries, "paired": comparisons,
        "label_version": gen.LABEL_VERSION, "dataset_hash": gen.dataset_hash(),
        "disclaimer": DISCLAIMER_FAKE if provider == "fake" else "Live-model run: see config.json for model and settings.",
        "scope_note": "Small synthetic set; raw counts shown with Wilson 95% intervals. Not a production accuracy claim.",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    (out / "per_case.jsonl").write_text("\n".join(per_case_lines) + "\n")
    (out / "config.json").write_text(json.dumps({
        "git_sha": _git_sha(), "dataset_hash": gen.dataset_hash(), "label_version": gen.LABEL_VERSION,
        "provider": provider, "model": ("fake-rule-based" if provider == "fake" else make_provider(provider).model),
        "prompt_version": PROMPT_VERSION, "sampling": {"temperature": None, "note": "provider defaults"},
        "limits": (limits or Limits()).__dict__, "variants": variants, "split": split,
        "timestamp": datetime.now(timezone.utc).isoformat(), "case_count": len(ids),
        "run_order": "fixed (deterministic provider); randomize order for live providers",
    }, indent=2))
    from .report import write_failures

    write_failures(out / "failures.md", rows_by_variant, labels, provider)
    return summary


def rescore(run_dir: Path) -> dict:
    """Recompute every variant summary from saved per-case outputs only."""
    rows_by_v: dict[str, list[dict]] = {}
    labels = {lb["case_id"]: lb for lb in gen.load_labels()}
    for line in (run_dir / "per_case.jsonl").read_text().splitlines():
        r = json.loads(line)
        r["score"] = score_case(labels[r["case_id"]], r["result"])
        rows_by_v.setdefault(r["variant"], []).append(r)
    return {v: summarize(rows) for v, rows in rows_by_v.items()}


def main_eval(args) -> int:
    variants = list(VARIANTS) if args.variant == "all" else [args.variant]
    if args.split in ("heldout", "all"):
        print("NOTE: held-out cases are for the final evaluation only. Freeze prompts/graph settings before running; "
              "tuning on these results invalidates them.")
    summary = run_eval(variants, args.provider, args.split, args.run_id)
    print(summary["disclaimer"])
    print(f"run {summary['run_id']}  dataset {summary['dataset_hash'][:12]}  split {summary['split']}")
    from .report import console_table

    print(console_table(summary))
    print(f"reports written to reports/eval/{summary['run_id']}/")
    return 0
