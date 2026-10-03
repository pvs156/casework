"""Typed decision / claim / action models. Single source of truth for JSON Schema + TS export."""
from __future__ import annotations

import hashlib
import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"


def payload_hash(obj: Any) -> str:
    canon = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(canon.encode()).hexdigest()


class Route(str, Enum):
    answer = "answer"
    clarify = "clarify"
    escalate = "escalate"


class CaseStatus(str, Enum):
    investigating = "investigating"
    needs_clarification = "needs_clarification"
    awaiting_approval = "awaiting_approval"
    completed = "completed"
    escalated = "escalated"
    failed = "failed"


class Issue(str, Enum):
    late_delivery = "late_delivery"
    duplicate_charge = "duplicate_charge"
    refund_request = "refund_request"
    other = "other"


class Confidence(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


ACTION_TYPES = ("create_ticket_note", "issue_credit", "issue_refund", "send_customer_message")
SENSITIVE_ACTIONS = frozenset({"issue_credit", "issue_refund", "send_customer_message"})


# The exact payload fields each action type hashes and the tool server re-derives. Single definition.
PAYLOAD_FIELDS = {
    "create_ticket_note": ("ticket_id", "text"),
    "issue_credit": ("order_id", "amount_cents", "currency"),
    "issue_refund": ("payment_id", "amount_cents", "currency"),
    "send_customer_message": ("customer_id", "text"),
}


def canonical_payload(action_type: str, payload: dict) -> dict:
    fields = PAYLOAD_FIELDS.get(action_type)
    if fields is None:
        raise ValueError(f"unknown action type: {action_type}")
    return {k: payload.get(k) for k in fields}


def action_payload_hash(action_type: str, payload: dict) -> str:
    return payload_hash({"type": action_type, "payload": canonical_payload(action_type, payload)})


def idempotency_key(case_id: str, action_type: str, approved_payload_hash: str) -> str:
    return payload_hash({"case_id": case_id, "type": action_type, "payload_hash": approved_payload_hash})


class Claim(BaseModel):
    claim_id: str
    text: str
    source_ids: list[str] = Field(default_factory=list)
    uncertainty: str = ""
    kind: Literal["order", "payment", "shipment", "policy", "ticket", "other"] = "other"


class Finding(BaseModel):
    claim_id: str
    text: str
    source_ids: list[str] = Field(default_factory=list)


class Objection(BaseModel):
    objection_id: str
    claim_id: str
    text: str
    requested_evidence: list[str] = Field(default_factory=list)
    resolved: bool = False
    resolution: str = ""


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: str
    payload: dict[str, Any]
    action_id: str = ""
    payload_hash: str = ""
    approval_required: bool = True
    basis: str = ""
    expected_record_version: int | None = None
    edited: bool = False

    def finalize(self, action_id: str) -> "ProposedAction":
        return self.model_copy(
            update={
                "action_id": action_id,
                "payload": canonical_payload(self.type, self.payload),
                "payload_hash": action_payload_hash(self.type, self.payload),
                "approval_required": self.type in SENSITIVE_ACTIONS,
            }
        )


class Decision(BaseModel):
    route: Route
    findings: list[Finding] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    proposed_actions: list[ProposedAction] = Field(default_factory=list)
    customer_draft: str = ""
    confidence_signal: Confidence = Confidence.low
    approval_required: bool = False
    evidence: list[str] = Field(default_factory=list)
    summary: str = ""
    verified: bool = False


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = "fake"
    cost_usd: float = 0.0
    latency_ms: float = 0.0  # time inside the model call(s), excluding pacing and backoff waits
    wait_ms: float = 0.0  # time spent waiting for rate limits / retries (a quota-compliance cost, not model time)
