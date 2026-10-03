"""Mechanics a free-tier live evaluation depends on: randomized order, stratified subsets, quota stops, resume."""
import json

import pytest

from casework.agent.llm import ProviderQuotaExhausted
from casework.agent.provider import FakeProvider
from casework.evaluation import generator as gen
from casework.evaluation.runner import pick_cases, run_eval, run_order


@pytest.fixture(scope="module", autouse=True)
def dataset():
    gen.write_dataset()


def labels():
    return {lb["case_id"]: lb for lb in gen.load_labels()}


def test_run_order_is_fixed_for_deterministic_providers_and_seeded_random_for_live_ones():
    ids = ["a", "b", "c", "d"]
    fixed = run_order(ids, ["single", "multi"], live=False, seed=1)
    assert fixed == [(c, v) for c in ids for v in ("single", "multi")]
    s1, s2, s3 = (run_order(ids, ["single", "multi"], True, s) for s in (5, 5, 6))
    assert s1 == s2 and s1 != s3 and sorted(s1) == sorted(fixed)  # reproducible from the recorded seed, a true permutation
    assert s1 != fixed


def test_variants_do_not_run_in_a_fixed_block_order_when_live():
    ids = [f"c{i}" for i in range(12)]
    order = run_order(ids, ["single", "multi", "multi_no_skeptic"], True, 99)
    firsts = [v for _, v in order[:12]]
    assert len(set(firsts)) > 1  # no variant systematically runs first


def test_pick_cases_is_stratified_across_templates():
    lb = labels()
    dev = gen.load_split()["dev"]
    picked = pick_cases(dev, lb, 8)
    assert len(picked) == 8 and len({lb[c]["template_id"] for c in picked}) == 8  # one per dev template first
    assert pick_cases(dev, lb, None) == dev and pick_cases(dev, lb, 999) == dev
    assert len({lb[c]["template_id"] for c in pick_cases(dev, lb, 12)}) == 8


class Stub(FakeProvider):
    """A 'live' provider stand-in: has a model id, counts calls, and can run out of quota."""
    model = "stub/model-1"

    def __init__(self, quota_after=None):
        self.calls, self.quota_after, self.exhausted = 0, quota_after, False

    def triage(self, case_text, order_id):
        self.calls += 1
        if self.quota_after is not None and self.calls > self.quota_after:
            self.exhausted = True
            raise ProviderQuotaExhausted("daily budget reached")
        return super().triage(case_text, order_id)


def test_quota_stop_saves_progress_and_resume_finishes_without_redoing_work(tmp_path):
    first = Stub(quota_after=2)
    s1 = run_eval(["single", "multi"], "stub", "dev", run_id="r1", out_root=tmp_path, max_cases=3, provider_obj=first, seed=11)
    assert s1["complete"] is False and 0 < s1["pairs_done"] < s1["pairs_planned"] == 6
    saved = [json.loads(x) for x in (tmp_path / "r1" / "per_case.jsonl").read_text().splitlines()]
    assert len(saved) == s1["pairs_done"] and all(r["score"] for r in saved)
    assert "INCOMPLETE" in s1["disclaimer"] and s1["model"] == "stub/model-1"
    cfg = json.loads((tmp_path / "r1" / "config.json").read_text())
    assert cfg["model"] == "stub/model-1" and cfg["run_order_seed"] == 11 and len(cfg["run_order"]) == 6

    second = Stub()
    s2 = run_eval(["single", "multi"], "stub", "dev", run_id="r1", out_root=tmp_path, max_cases=3, provider_obj=second, seed=11,
                  resume=True)
    assert s2["complete"] is True and s2["pairs_done"] == 6
    final = [json.loads(x) for x in (tmp_path / "r1" / "per_case.jsonl").read_text().splitlines()]
    assert len({(r["case_id"], r["variant"]) for r in final}) == 6  # no pair twice, none missing
    done_before = {(r["case_id"], r["variant"]) for r in saved}
    assert second.calls > 0 and all((r["case_id"], r["variant"]) in done_before for r in saved)
    assert "Live-model run with `stub/model-1`" in s2["disclaimer"] and "INCOMPLETE" not in s2["disclaimer"]


def test_a_quota_stopped_case_is_not_scored_as_a_failure(tmp_path):
    s = run_eval(["single"], "stub", "dev", run_id="r2", out_root=tmp_path, max_cases=2, provider_obj=Stub(quota_after=0), seed=1)
    assert s["pairs_done"] == 0 and s["complete"] is False and s["variants"] == {}
    assert (tmp_path / "r2" / "per_case.jsonl").read_text() == ""


def test_deterministic_runs_keep_the_fixed_order_and_say_so(tmp_path):
    s = run_eval(["single", "multi"], "fake", "dev", run_id="r3", out_root=tmp_path, max_cases=2)
    cfg = json.loads((tmp_path / "r3" / "config.json").read_text())
    assert s["complete"] and cfg["run_order"].startswith("fixed") and cfg["run_order_seed"] is None
