"""SQLAlchemy Core tables for the synthetic store, run state, receipts, approvals and actions."""
from __future__ import annotations

from sqlalchemy import (
    Column, ForeignKey, Integer, MetaData, String, Table, Text, UniqueConstraint,
)

metadata = MetaData()

customers = Table(
    "customers", metadata,
    Column("customer_id", String, primary_key=True),
    Column("display_name", String, nullable=False),
    Column("email_alias", String, nullable=False),
)

orders = Table(
    "orders", metadata,
    Column("order_id", String, primary_key=True),
    Column("customer_id", String, ForeignKey("customers.customer_id"), nullable=False),
    Column("placed_at", String, nullable=False),
    Column("items_json", Text, nullable=False),
    Column("subtotal_cents", Integer, nullable=False),
    Column("shipping_cents", Integer, nullable=False),
    Column("total_cents", Integer, nullable=False),
    Column("currency", String, nullable=False),
    Column("status", String, nullable=False),
    Column("promised_delivery_at", String, nullable=False),
    Column("delivered_at", String),
    Column("version", Integer, nullable=False, default=1),
    Column("updated_at", String, nullable=False),
)

payments = Table(
    "payments", metadata,
    Column("payment_id", String, primary_key=True),
    Column("order_id", String, ForeignKey("orders.order_id"), nullable=False),
    Column("customer_id", String, ForeignKey("customers.customer_id"), nullable=False),
    Column("kind", String, nullable=False),
    Column("status", String, nullable=False),
    Column("amount_cents", Integer, nullable=False),
    Column("currency", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("settled_at", String),
    Column("reversed_at", String),
    Column("parent_payment_id", String),
)

shipments = Table(
    "shipments", metadata,
    Column("shipment_id", String, primary_key=True),
    Column("order_id", String, ForeignKey("orders.order_id"), nullable=False),
    Column("carrier", String, nullable=False),
    Column("status", String, nullable=False),
    Column("delivered_at", String),
    Column("updated_at", String, nullable=False),
)

shipment_events = Table(
    "shipment_events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("shipment_id", String, ForeignKey("shipments.shipment_id"), nullable=False),
    Column("kind", String, nullable=False),
    Column("occurred_at", String, nullable=False),
)

tickets = Table(
    "tickets", metadata,
    Column("ticket_id", String, primary_key=True),
    Column("customer_id", String, ForeignKey("customers.customer_id"), nullable=False),
    Column("order_id", String),
    Column("created_at", String, nullable=False),
    Column("status", String, nullable=False),
    Column("summary", Text, nullable=False),
)

ticket_messages = Table(
    "ticket_messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticket_id", String, ForeignKey("tickets.ticket_id"), nullable=False),
    Column("author", String, nullable=False),
    Column("text", Text, nullable=False),
)

policies = Table(
    "policies", metadata,
    Column("policy_id", String, primary_key=True),
    Column("category", String, nullable=False),
    Column("version", Integer, nullable=False),
    Column("title", String, nullable=False),
    Column("effective_from", String, nullable=False),
    Column("effective_until", String),
    Column("governing_event", String, nullable=False),
    Column("rules_json", Text, nullable=False),
    UniqueConstraint("category", "version"),
)

policy_passages = Table(
    "policy_passages", metadata,
    Column("passage_id", String, primary_key=True),
    Column("policy_id", String, ForeignKey("policies.policy_id"), nullable=False),
    Column("section", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("text_hash", String, nullable=False),
)

operators = Table(
    "operators", metadata,
    Column("operator_id", String, primary_key=True),
    Column("display_name", String, nullable=False),
    Column("role", String, nullable=False),
    Column("token_hash", String, nullable=False),
)

cases = Table(
    "cases", metadata,
    Column("case_id", String, primary_key=True),
    Column("customer_id", String, ForeignKey("customers.customer_id"), nullable=False),
    Column("order_id", String),
    Column("operator_id", String, nullable=False),
    Column("case_text", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    Column("idempotency_key", String, unique=True),
)

runs = Table(
    "runs", metadata,
    Column("run_id", String, primary_key=True),
    Column("case_id", String, ForeignKey("cases.case_id"), nullable=False),
    Column("variant", String, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
    Column("updated_at", String, nullable=False),
    Column("decision_json", Text),
    Column("pending_json", Text),
    Column("state_json", Text),
    Column("terminal_reason", Text),
)

events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_id", String, nullable=False),
    Column("sequence", Integer, nullable=False),
    Column("node", String, nullable=False),
    Column("type", String, nullable=False),
    Column("ts", String, nullable=False),
    Column("trace_id", String, nullable=False),
    Column("schema_version", String, nullable=False),
    Column("payload_json", Text, nullable=False),
    UniqueConstraint("run_id", "sequence"),
)

receipts = Table(
    "receipts", metadata,
    Column("receipt_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("case_id", String, nullable=False),
    Column("tool", String, nullable=False),
    Column("request_json", Text, nullable=False),
    Column("response_json", Text, nullable=False),
    Column("response_hash", String, nullable=False),
    Column("created_at", String, nullable=False),
)

approvals = Table(
    "approvals", metadata,
    Column("approval_id", String, primary_key=True),
    Column("run_id", String, nullable=False),
    Column("case_id", String, nullable=False),
    Column("action_id", String, nullable=False),
    Column("approver_id", String, nullable=False),
    Column("decision", String, nullable=False),
    Column("payload_hash", String, nullable=False),
    Column("comment", Text),
    Column("token_hash", String),
    Column("expires_at", String),
    Column("used_at", String),
    Column("created_at", String, nullable=False),
    UniqueConstraint("run_id", "action_id"),
)

action_events = Table(
    "action_events", metadata,
    Column("action_id", String, primary_key=True),
    Column("case_id", String, nullable=False),
    Column("run_id", String, nullable=False),
    Column("action_type", String, nullable=False),
    Column("payload_hash", String, nullable=False),
    Column("approval_id", String),
    Column("idempotency_key", String, nullable=False, unique=True),
    Column("result_receipt_id", String),
    Column("result_json", Text),
    Column("status", String, nullable=False),
    Column("created_at", String, nullable=False),
)

credits = Table(
    "credits", metadata,
    Column("credit_id", String, primary_key=True),
    Column("order_id", String, ForeignKey("orders.order_id"), nullable=False, unique=True),
    Column("customer_id", String, nullable=False),
    Column("amount_cents", Integer, nullable=False),
    Column("currency", String, nullable=False),
    Column("action_id", String, nullable=False),
)

refunds = Table(
    "refunds", metadata,
    Column("refund_id", String, primary_key=True),
    Column("payment_id", String, ForeignKey("payments.payment_id"), nullable=False),
    Column("amount_cents", Integer, nullable=False),
    Column("currency", String, nullable=False),
    Column("action_id", String, nullable=False),
)

messages = Table(
    "messages", metadata,
    Column("message_id", String, primary_key=True),
    Column("customer_id", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("text_hash", String, nullable=False),
    Column("action_id", String, nullable=False),
)

notes = Table(
    "notes", metadata,
    Column("note_id", String, primary_key=True),
    Column("ticket_id", String, nullable=False),
    Column("text", Text, nullable=False),
    Column("action_id", String, nullable=False),
)

FIXTURE_TABLES = (
    customers, orders, payments, shipments, shipment_events, tickets, ticket_messages, policies, policy_passages,
)
