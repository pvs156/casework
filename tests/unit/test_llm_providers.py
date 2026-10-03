import json

import httpx
import pytest

from casework.agent.groq_provider import BASE_URL, DEFAULT_MODEL, GroqProvider, Pacer
from casework.agent.llm import (
    MAction, MClaims, MDecision, MSingle, MSkeptic, MTriage, ProviderQuotaExhausted, ProviderUnavailable,
    compact_facts, strict_schema, to_decision,
)
from casework.agent.provider import ProviderError

MODELS = [MTriage, MClaims, MSkeptic, MDecision, MSingle]


def _walk(node, path=""):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, f"{path}/{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


@pytest.mark.parametrize("model", MODELS)
def test_schemas_satisfy_groq_strict_mode_rules(model):
    schema = strict_schema(model)
    text = json.dumps(schema)
    assert "$ref" not in text and "$defs" not in text and '"default"' not in text
    for path, node in _walk(schema):
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False, path
            assert node["required"] == list(node["properties"]), path  # every property required (optionals are null unions)


def test_flat_action_converts_to_the_canonical_payload():
    m = MDecision(route="answer", findings=[{"claim_id": "c", "text": "t", "source_ids": ["rcpt_1"]}], proposed_actions=[
        MAction(type="issue_credit", order_id="ord_1", amount_cents=1000, currency="USD", payment_id=None, text=None, basis="b"),
        MAction(type="send_customer_message", customer_id="cus_1", text="hello")])
    d = to_decision(m)
    assert d.proposed_actions[0].payload == {"order_id": "ord_1", "amount_cents": 1000, "currency": "USD"}
    assert d.proposed_actions[1].payload == {"customer_id": "cus_1", "text": "hello"}
    assert d.evidence == ["rcpt_1"] and d.verified is False  # verification and confidence are never model-authored


def test_missing_action_fields_become_null_and_are_left_for_the_verifier():
    d = to_decision(MDecision(route="answer", proposed_actions=[MAction(type="issue_credit", order_id="ord_1")]))
    assert d.proposed_actions[0].payload["amount_cents"] is None


def test_compact_facts_drops_derived_duplicates_and_trims_ticket_text():
    facts = {"payments": [{"payment_id": "p"}], "settled": [{"payment_id": "p"}], "pending": [], "reversed": [], "refunded": [],
             "other_order_tickets": [{}], "tickets": [{"ticket_id": "t", "messages": [{"author": "a", "text": "x" * 900}] * 9}],
             "policy_applicable": {"refund": [{"passage_id": "pol_x", "policy_id": "pol", "version": 1, "section": "1", "text": "t",
                                               "rules": {}, "effective_from": "a", "effective_until": None, "retrieval_score": 1}]},
             "policy_context": [{"passage_id": "pol_y", "policy_id": "q", "version": 1, "category": "c", "applicability": "expired", "text": "long"}]}
    c = compact_facts(facts)
    assert "settled" not in c and "other_order_tickets" not in c
    assert len(c["tickets"][0]["messages"]) == 4 and len(c["tickets"][0]["messages"][0]["text"]) == 240
    assert "text" not in c["policy_context"][0] and "retrieval_score" not in c["policy_applicable"]["refund"][0]


# ----------------------------------------------------------------------------- Groq
TRIAGE_JSON = json.dumps({"issues": ["late_delivery"], "plan": ["get_order"], "order_id": "ord_1", "clarification": ""})


def completion(content=TRIAGE_JSON, pt=300, ct=40):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": pt, "completion_tokens": ct}})


class Fake:
    """Fake clock + sleep so pacing/backoff tests never actually wait."""

    def __init__(self):
        self.t, self.slept = 0.0, []

    def clock(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def make(handler, fake=None, **kw):
    fake = fake or Fake()
    client = httpx.Client(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    pacer = Pacer(rpm=28, tpm=7500, tpd=190_000, rpd=950, clock=fake.clock, sleep=fake.sleep)
    return GroqProvider(api_key="test-key-123", client=client, pacer=pacer, sleep=fake.sleep, **kw), fake


def test_request_uses_strict_json_schema_exact_model_id_and_key_only_in_the_header():
    seen = {}

    def handler(req):
        seen["body"], seen["auth"], seen["url"] = json.loads(req.content), req.headers["authorization"], str(req.url)
        return completion()

    prov, _ = make(handler)
    out, usage = prov.triage("late", "ord_1")
    b = seen["body"]
    assert prov.model == DEFAULT_MODEL == "openai/gpt-oss-120b" and b["model"] == "openai/gpt-oss-120b"
    assert b["response_format"]["type"] == "json_schema" and b["response_format"]["json_schema"]["strict"] is True
    assert b["temperature"] == 0 and b["reasoning_effort"] == "low"
    assert seen["auth"] == "Bearer test-key-123" and "test-key-123" not in json.dumps(b) and seen["url"].endswith("/chat/completions")
    assert out.issues[0].value == "late_delivery" and usage.input_tokens == 300 and usage.output_tokens == 40
    assert usage.model == "openai/gpt-oss-120b" and usage.cost_usd == 0.0  # free tier: tokens are tracked, dollars are not


def test_429_waits_for_retry_after_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "7"}, text="rate limit") if len(calls) == 1 else completion()

    prov, fake = make(handler)
    prov.triage("late", "ord_1")
    assert len(calls) == 2 and any(s >= 7 for s in fake.slept) and prov.stats["rate_limited"] == 1 and prov.stats["retries"] == 1


def test_persistent_429_and_5xx_become_provider_unavailable_after_bounded_retries():
    prov, _ = make(lambda r: httpx.Response(429, headers={"retry-after": "1"}, text="slow down"), max_retries=3)
    with pytest.raises(ProviderUnavailable):
        prov.triage("late", "ord_1")
    assert prov.stats["requests"] == 4  # 1 try + 3 retries, then give up
    prov2, _ = make(lambda r: httpx.Response(503, text="down"), max_retries=2)
    with pytest.raises(ProviderUnavailable) as e:
        prov2.triage("late", "ord_1")
    assert "test-key-123" not in str(e.value)


def test_daily_limit_is_a_quota_stop_not_a_scored_failure():
    prov, _ = make(lambda r: httpx.Response(429, text='{"error":{"message":"Rate limit reached ... tokens per day (TPD)"}}'))
    with pytest.raises(ProviderQuotaExhausted):
        prov.triage("late", "ord_1")
    assert prov.exhausted is True
    assert not issubclass(ProviderQuotaExhausted, ProviderError)  # must never be swallowed as a per-case schema failure


def test_strict_rejection_falls_back_once_to_best_effort():
    modes = []

    def handler(req):
        body = json.loads(req.content)
        modes.append(body["response_format"]["json_schema"]["strict"])
        return httpx.Response(400, text="schema not supported in strict mode") if body["response_format"]["json_schema"]["strict"] else completion()

    prov, _ = make(handler)
    prov.triage("late", "ord_1")
    assert modes == [True, False] and prov.stats["strict_fallbacks"] == 1


def test_malformed_or_missing_content_is_a_provider_error_not_a_crash():
    prov, _ = make(lambda r: completion("sorry, I cannot"))
    with pytest.raises(ProviderError):
        prov.triage("late", "ord_1")
    prov2, _ = make(lambda r: completion(json.dumps({"issues": ["nonsense"], "plan": []})))
    with pytest.raises(ProviderError):
        prov2.triage("late", "ord_1")


def test_missing_key_fails_closed_without_a_network_call(monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    called = []
    prov = GroqProvider(api_key=None, client=httpx.Client(transport=httpx.MockTransport(lambda r: called.append(1) or completion()), base_url=BASE_URL))
    with pytest.raises(ProviderUnavailable):
        prov.triage("late", "ord_1")
    assert called == []


# ----------------------------------------------------------------------------- pacing
def test_pacer_waits_for_the_token_window_to_clear():
    f = Fake()
    p = Pacer(rpm=28, tpm=7500, tpd=190_000, rpd=950, clock=f.clock, sleep=f.sleep)
    p.acquire(5000)
    p.acquire(2000)  # fits: 7000 <= 7500
    assert f.slept == []
    p.acquire(2000)  # 9000 would exceed 7500/min: must wait for the first request to leave the 60 s window
    assert sum(f.slept) >= 59 and p.waited >= 59


def test_pacer_respects_requests_per_minute_and_settles_real_token_counts():
    f = Fake()
    p = Pacer(rpm=3, tpm=100_000, tpd=1_000_000, rpd=1000, clock=f.clock, sleep=f.sleep)
    for _ in range(3):
        p.acquire(10)
    assert f.slept == []
    p.acquire(10)
    assert sum(f.slept) >= 59
    t = p.acquire(1000)
    p.settle(t, 120)
    assert p.day_tokens < 1000 + 40 + 1000 and p.window[-1][1] == 120


def test_pacer_raises_quota_exhausted_for_daily_limits_and_unavoidable_oversize():
    f = Fake()
    p = Pacer(rpm=28, tpm=7500, tpd=1000, rpd=950, clock=f.clock, sleep=f.sleep)
    with pytest.raises(ProviderQuotaExhausted):
        p.acquire(1500)
    p2 = Pacer(rpm=28, tpm=7500, tpd=1_000_000, rpd=2, clock=f.clock, sleep=f.sleep)
    p2.acquire(10), p2.acquire(10)
    with pytest.raises(ProviderQuotaExhausted):
        p2.acquire(10)
    p3 = Pacer(rpm=28, tpm=7500, tpd=1_000_000, rpd=950, clock=f.clock, sleep=f.sleep)
    with pytest.raises(ProviderUnavailable):
        p3.acquire(9000)  # can never fit the per-minute limit: fail loudly instead of waiting forever


# ----------------------------------------------------------------------------- latency split, truncation, diagnostics
def test_usage_separates_model_time_from_waiting():
    def handler(req):
        return completion()

    prov, fake = make(handler)
    # a pre-filled window forces the pacer to wait before the request is allowed to go out
    prov.pacer.window.append((fake.t, 7000))
    out, usage = prov.triage("late", "ord_1")
    assert usage.latency_ms >= 0 and usage.wait_ms >= 0
    assert prov.pacer.waited >= 59  # it did wait for the window, and that wait is accounted for elsewhere, not as model time


def test_wall_time_budget_does_not_count_provider_waits():
    from casework.agent.runtime import NodeBudget
    from casework.config import Limits
    from casework.contracts.models import Usage

    class D:
        limits = Limits(max_wall_seconds=90)

    nb = NodeBudget(D(), {"budget": {"other": {"elapsed_s": 80.0, "wait_s": 0.0}}}, "node")
    nb.own["elapsed_s"] = 30.0  # 110 s of wall clock in total ...
    from casework.agent.runtime import BudgetExhausted

    with pytest.raises(BudgetExhausted):
        nb.check_wall_and_spend()
    nb.after_model(Usage(latency_ms=2000, wait_ms=45000))  # ... but 45 s of it was pacing: 65 s of real run time
    nb.check_wall_and_spend()
    assert nb.own["model_ms"] == 2000 and nb.own["wait_s"] == 45.0


def test_truncated_output_is_retried_once_with_more_room_then_fails_clearly():
    sizes = []

    def handler(req):
        sizes.append(json.loads(req.content)["max_completion_tokens"])
        if len(sizes) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": '{"issues": ["late'}, "finish_reason": "length"}],
                                             "usage": {"prompt_tokens": 300, "completion_tokens": 4000}})
        return completion()

    prov, _ = make(handler)
    out, _ = prov.triage("late", "ord_1")
    assert sizes == [4000, 8000] and prov.stats["truncations"] == 1 and out.issues[0].value == "late_delivery"
    always, _ = make(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": "{"}, "finish_reason": "length"}],
                                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}}))
    with pytest.raises(ProviderError) as e:
        always.triage("late", "ord_1")
    assert "truncated" in str(e.value)


def test_schema_failure_messages_name_the_field_but_never_echo_model_text():
    prov, _ = make(lambda r: completion(json.dumps({"issues": ["SECRET-NONSENSE"], "plan": []})))
    with pytest.raises(ProviderError) as e:
        prov.triage("late", "ord_1")
    msg = str(e.value)
    assert "issues" in msg and "SECRET-NONSENSE" not in msg


def test_strict_refusal_reason_is_recorded_for_diagnosis():
    def handler(req):
        strict = json.loads(req.content)["response_format"]["json_schema"]["strict"]
        return httpx.Response(400, text="json_validate_failed: schema too complex") if strict else completion()

    prov, _ = make(handler)
    prov.triage("late", "ord_1")
    assert prov.stats["strict_fallbacks"] == 1 and "schema too complex" in prov.stats["strict_refusals"][0]


# ----------------------------------------------------------------------------- prompts-v2: spell out what may be cited
def test_citable_ids_are_receipts_and_applicable_passages_never_business_ids():
    from casework.agent.llm import SYSTEM_COMMON, citable_ids

    facts = {"order": {"order_id": "ord_1", "receipt_id": "rcpt_o"}, "payments_receipt_id": "rcpt_p", "shipments_receipt_id": "rcpt_s",
             "tickets_receipt_id": "rcpt_t", "policy_receipts": {"shipping_credit": "rcpt_pol"},
             "payments": [{"payment_id": "pay_1"}],
             "policy_applicable": {"shipping_credit": [{"passage_id": "pol_ship_v1_p2"}]},
             "policy_context": [{"passage_id": "pol_ship_v2_p2", "applicability": "future"}]}
    ids = citable_ids(facts)
    assert ids == ["pol_ship_v1_p2", "rcpt_o", "rcpt_p", "rcpt_pol", "rcpt_s", "rcpt_t"]
    assert not any(i.startswith(("pay_", "ord_", "ship_", "ticket_")) for i in ids) and "pol_ship_v2_p2" not in ids
    full = {"passage_id": "pol_ship_v1_p2", "policy_id": "pol_ship_v1", "version": 1, "section": "2", "text": "t", "rules": {},
            "effective_from": "a", "effective_until": None}
    facts["policy_applicable"] = {"shipping_credit": [full]}
    facts["policy_context"] = [{"passage_id": "pol_ship_v2_p2", "policy_id": "q", "version": 2, "category": "shipping_credit", "applicability": "future"}]
    assert compact_facts(facts)["citable_source_ids"] == ids and "business id" in SYSTEM_COMMON


def test_prompt_version_is_bumped_so_v1_results_are_not_confused_with_v2():
    from casework.evaluation.runner import PROMPT_VERSION

    assert PROMPT_VERSION == "prompts-v2"
