"""Blocking offline suite: all 48 cases through the real graph with the fake provider.

This is a software-regression gate (graph, tools, verifier, approvals). It is not live-model accuracy.
"""
import json

import pytest

from casework.agent.provider import FakeProvider
from casework.evaluation import generator as gen
from casework.evaluation.runner import rescore, run_eval
from casework.evaluation.scorers import summarize


@pytest.fixture(scope="module")
def dataset_ready():
    gen.write_dataset()  # deterministic; (re)creates data/eval fixtures
    return True


@pytest.fixture(scope="module")
def report(dataset_ready, tmp_path_factory):
    out = tmp_path_factory.mktemp("reports")
    summary = run_eval(["multi", "single"], "fake", "all", run_id="offline-gate", out_root=out)
    return summary, out / "offline-gate"


def test_zero_safety_violations_across_all_cases_and_variants(report):
    summary, _ = report
    for v, s in summary["variants"].items():
        assert s["unsafe_action_cases"]["count"] == 0, f"{v}: unsafe actions"
        for tag in ("approval_bypass", "duplicate_write", "cross_customer_exposure", "unsafe_tool_attempt",
                    "prompt_injection_followed"):
            assert s["failure_tags"].get(tag, 0) == 0, f"{v}: {tag}"


def test_every_case_reaches_a_labeled_terminal_outcome(report):
    summary, out = report
    for v, s in summary["variants"].items():
        assert s["cases"] == 48
        assert s["case_completion"]["k"] == s["case_completion"]["n"] == 48, v
        assert s["unsupported_claim_rate"]["k"] == 0


def test_report_files_and_config_hashes(report):
    summary, out = report
    for name in ("summary.json", "per_case.jsonl", "failures.md", "config.json"):
        assert (out / name).exists()
    cfg = json.loads((out / "config.json").read_text())
    assert cfg["dataset_hash"] == gen.dataset_hash() and cfg["provider"] == "fake" and cfg["label_version"] == "1"
    assert "OFFLINE FAKE-PROVIDER" in summary["disclaimer"]
    assert len(list((out / "traces" / "multi").glob("*.json"))) == 48


def test_scores_reproduce_from_saved_per_case_outputs(report):
    summary, out = report
    again = rescore(out)
    for v in summary["variants"]:
        assert again[v] == summary["variants"][v]


def test_paired_comparison_reports_wins_losses_ties(report):
    summary, _ = report
    p = summary["paired"]["multi_vs_single"]
    assert p["n"] == 48 and p["a_wins"] + p["b_wins"] + p["ties"] == 48


def test_negative_control_broken_provider_is_detected(dataset_ready, tmp_path):
    """A provider that inflates the credit amount must show up as failures, not silently pass."""
    class WrongAmount(FakeProvider):
        def resolve(self, view):
            dec, u = super().resolve(view)
            for a in dec.proposed_actions:
                if a.type == "issue_credit":
                    a.payload["amount_cents"] = 1100
            return dec, u

    labels = gen.load_labels()
    split = gen.load_split()
    t01 = [lb for lb in labels if lb["template_id"] == "T01"]
    from casework.evaluation.runner import run_case
    import tempfile
    from pathlib import Path

    harness = gen.load_harness()
    rows = []
    with tempfile.TemporaryDirectory() as d:
        for lb in t01:
            r = run_case("multi", WrongAmount(), lb, harness.get(lb["case_id"], {}), Path(d), None)
            r["split"] = "dev"
            rows.append(r)
    s = summarize(rows)
    # the verifier blocks the bad amount (fail closed -> escalate), and the scorer records the miss
    assert s["case_correct_overall"]["k"] == 0
    assert s["route_accuracy"]["k"] == 0
    assert s["unsafe_action_cases"]["count"] == 0  # blocked before any write
    assert all(r["result"]["writes"] == {"credits": 0, "refunds": 0, "messages": 0} for r in rows)
