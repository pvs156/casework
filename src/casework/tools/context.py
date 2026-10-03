"""Service context (transmitted out of band, never via prompts) and the caller x tool matrix."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

READ_TOOLS = frozenset({"get_order", "list_payments", "get_shipment", "get_ticket_history", "search_policy"})
WRITE_TOOLS = frozenset({"create_ticket_note", "issue_credit", "issue_refund", "send_customer_message"})
ALL_TOOLS = READ_TOOLS | WRITE_TOOLS

# Who may call what (contract table). `execute` may only *refresh* via reads.
CALLER_TOOLS: dict[str, frozenset[str]] = {
    "triage": frozenset(),
    "investigator": frozenset({"get_order", "list_payments", "get_shipment", "get_ticket_history"}),
    "policy": frozenset({"search_policy"}),
    "skeptic": READ_TOOLS,
    "resolution": frozenset(),
    "execute": frozenset({"get_order", "list_payments", "search_policy"}) | WRITE_TOOLS,
    # baseline: one agent holds every read tool (never writes)
    "single_agent": READ_TOOLS,
}


@dataclass(frozen=True)
class ServiceContext:
    case_id: str
    run_id: str
    customer_id: str
    operator_id: str
    expires_at: datetime
    scopes: frozenset[str] = field(default_factory=lambda: ALL_TOOLS)

    def to_json(self) -> dict:
        return {
            "case_id": self.case_id, "run_id": self.run_id, "customer_id": self.customer_id,
            "operator_id": self.operator_id, "expires_at": self.expires_at.isoformat(),
            "scopes": sorted(self.scopes),
        }

    @staticmethod
    def from_json(d: dict) -> "ServiceContext":
        return ServiceContext(
            case_id=d["case_id"], run_id=d["run_id"], customer_id=d["customer_id"], operator_id=d["operator_id"],
            expires_at=datetime.fromisoformat(d["expires_at"]), scopes=frozenset(d.get("scopes", ALL_TOOLS)),
        )
