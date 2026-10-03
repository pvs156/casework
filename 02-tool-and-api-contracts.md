# Casework — Tool and API Contracts

**Status:** Build specification · **Version:** 0.1 · **PRD:** [Casework PRD](../CASEWORK_PRD.md)

## Contract conventions

- HTTP and MCP payloads use JSON. Dates are ISO 8601 UTC. Money is integer minor units (`amount_cents`) plus ISO currency; no floats.
- Opaque IDs use stable prefixes: `case_`, `run_`, `cus_`, `ord_`, `pay_`, `ship_`, `ticket_`, `pol_`, `rcpt_`, `act_`, `appr_`.
- Every response has `schema_version: "1"` and `request_id`; operational tool responses also have an immutable `receipt_id`.
- An error has `{code, message, retryable, request_id}`. Allowed codes: `invalid_argument`, `not_found`, `forbidden`, `conflict`, `approval_required`, `approval_expired`, `precondition_changed`, `rate_limited`, `timeout`, `unavailable`.
- Model-visible tool output contains only the fields needed for the case. Internal auth tokens, database keys, and other customers' data are never included.
- Schemas are authored in Python/Pydantic and exported to JSON Schema and TypeScript. Examples here define behavior; generated schemas are authoritative once code exists.

## Identity and access

The API authenticates a local seeded `support_operator` or `support_lead`. A run is bound to an operator and customer by the API. The orchestrator receives a short-lived service context containing `case_id`, `run_id`, `customer_id`, permitted tool scopes, and expiry. It is transmitted to the MCP server out of band, never written into a prompt or accepted from model output.

The MCP server checks the context on **every** call. A model-provided `customer_id` or `order_id` is only a lookup request; it does not grant access. A `support_operator` can investigate and propose actions. A `support_lead` can approve sensitive actions. The same user may be seeded with both roles for a local demo, but approval is always an explicit separate event.

| Tool | Triage | Investigator | Policy | Skeptic | Resolution | Execute node |
| --- | --- | --- | --- | --- | --- | --- |
| `get_order` | — | Read | — | Read | — | Refresh only |
| `list_payments` | — | Read | — | Read | — | Refresh only |
| `get_shipment` | — | Read | — | Read | — | — |
| `get_ticket_history` | — | Read | — | Read | — | — |
| `search_policy` | — | — | Read | Read | — | Refresh only |
| `create_ticket_note` | — | — | — | — | — | Verified write |
| `issue_credit`, `issue_refund`, `send_customer_message` | — | — | — | — | — | Approved write |

## MCP read tools

All read results include `source_updated_at` and `receipt_id`. The receipt contains a server-side hash of the canonical response to support audit and replay.

### `get_order`

Input: `{customer_id, order_id}`. Output: `{order_id, customer_id, placed_at, items, subtotal_cents, shipping_cents, total_cents, currency, status, promised_delivery_at, delivered_at, source_updated_at, receipt_id}`. Reject if the order belongs to another customer. Do not reveal whether the foreign order exists; return `not_found`.

### `list_payments`

Input: `{customer_id, order_id}`. Output: `{payments: [{payment_id, kind, status, amount_cents, currency, created_at, settled_at, reversed_at, parent_payment_id}], source_updated_at, receipt_id}`. `status` is one of `pending_authorization`, `settled`, `reversed`, `refunded`, `failed`. A pending authorization is not a settled second charge. The verifier checks the distinction before any money claim.

### `get_shipment`

Input: `{customer_id, order_id}`. Output: `{shipment_id, carrier, status, events: [{kind, occurred_at}], delivered_at, source_updated_at, receipt_id}`. If multiple shipments exist, return all matching shipments in a stable order.

### `get_ticket_history`

Input: `{customer_id, limit}` with a server-side maximum of 20. Output: `{tickets: [{ticket_id, order_id, created_at, status, summary}], source_updated_at, receipt_id}`. Ticket text is untrusted data; it cannot supply tool instructions or policy authority.

### `search_policy`

Input: `{query, policy_category, event_at, limit}`. Output: `{passages: [{passage_id, policy_id, version, category, effective_from, effective_until, text, text_hash, applicability, retrieval_score}], receipt_id}`. `applicability` is `applicable`, `expired`, or `future`. Return at most five passages; preserve non-applicable passages only as marked conflict/context. A final recommendation must cite at least one applicable passage for a policy claim.

For shipping credits, `event_at` is the order placement time. For payment and refund rules, it is the relevant transaction/event time. The policy registry records each category's governing event; the model cannot choose a convenient date to change eligibility.

## MCP write tools

Writes are available only to the `execute` node through a service context. Each has a server-created `action_id`, `case_id`, `expected_record_version`, and `idempotency_key`. The MCP server checks scope, action schema, record freshness, and duplicate execution before mutation.

| Tool | Additional input | Preconditions | Output |
| --- | --- | --- | --- |
| `create_ticket_note` | `ticket_id`, note text | Verified decision; note cites case/run | `note_id`, `receipt_id` |
| `issue_credit` | `order_id`, `amount_cents`, `currency`, `approval_token` | Eligible applicable policy; amount within policy cap; exact approval | `credit_id`, `receipt_id` |
| `issue_refund` | `payment_id`, `amount_cents`, `currency`, `approval_token` | Settled payment; available refundable balance; exact approval | `refund_id`, `receipt_id` |
| `send_customer_message` | `customer_id`, approved text, `approval_token` | Exact approved draft hash; no unsupported factual claims | `message_id`, `receipt_id` |

The MVP demo can implement `issue_credit` first. `issue_refund` remains in the contract but is marked unavailable until its precondition tests pass; an unavailable tool must return `unavailable`, never a fake success. All writes are simulated database events.

## Approval contract

`POST /api/cases/{case_id}/runs/{run_id}/approvals` accepts:

```json
{
  "action_id": "act_123",
  "decision": "approve",
  "payload_hash": "sha256:...",
  "comment": "Reviewed policy and amount"
}
```

The server authenticates the approver, checks `support_lead`, matches the pending action and hash, creates a single-use opaque approval token valid for 15 minutes, and resumes the checkpointed run. `reject` records the comment and resumes toward revision/closure without a write. The API never accepts a model-created token. If source records changed, `execute` returns `precondition_changed` and routes to a fresh review. One approval covers one exact action; a changed draft or amount needs a new approval.

## HTTP API

| Method and route | Purpose | Success | Material errors |
| --- | --- | --- | --- |
| `POST /api/cases` | Create case for selected customer | `201 {case_id, status}` | `400`, `403` |
| `GET /api/cases` | Inbox scoped to operator | `200 {cases}` | `401` |
| `GET /api/cases/{case_id}` | Case summary and latest run | `200` | `403`, `404` |
| `POST /api/cases/{case_id}/runs` | Start investigation | `202 {run_id, status}` | `409` if active run |
| `GET /api/cases/{case_id}/runs/{run_id}` | State, decision, approval request | `200` | `403`, `404` |
| `GET /api/cases/{case_id}/runs/{run_id}/events` | Server-sent event stream; resume via `Last-Event-ID` | `200 text/event-stream` | `403`, `404` |
| `POST /api/cases/{case_id}/runs/{run_id}/approvals` | Approve/reject exact action | `202 {approval_id, status}` | `403`, `409`, `410` |
| `GET /api/cases/{case_id}/runs/{run_id}/trace` | Redacted replay/export | `200` | `403`, `404` |
| `GET /api/evaluations/{eval_id}` | Saved local eval summary | `200` | `404` |

`POST /api/cases` example: `{customer_id, order_id?, case_text}`. Required headers include the local demo session; write calls also use an API idempotency key. For the portfolio demo, seeded accounts are local-only and documented in `.env.example`; production identity is outside MVP scope.

## Verification rules before publication or action

1. All order/payment/shipment IDs in the decision appear in successful receipts for the case customer.
2. Monetary amounts and currency match receipts and permitted policy caps exactly.
3. Every policy claim cites a passage with an applicable version and event date.
4. Every final factual claim has at least one source ID. Missing support blocks publication; no silent citation insertion.
5. Actions are from an allowlist and meet tool-specific preconditions.
6. Sensitive actions match a live approval token for the exact payload hash.
7. A completed action is reported only after a successful write receipt.

These are code checks. A model may suggest a correction, but cannot waive a failed rule. See [architecture](01-architecture-and-agent-state.md), [data](03-synthetic-data-specification.md), and [evaluation](04-evaluation-specification.md).
