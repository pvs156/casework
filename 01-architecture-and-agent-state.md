# Casework — Architecture and Agent State

**Status:** Build specification · **Version:** 0.1 · **PRD:** [Casework PRD](../CASEWORK_PRD.md)

## Purpose and boundaries

Casework investigates a synthetic customer case, proposes a supported resolution, and performs only permitted simulated actions. FastAPI owns the HTTP surface; LangGraph owns the run lifecycle; an MCP server owns operational tools and enforcement; PostgreSQL stores application and checkpoint state; Next.js presents the run. Claude supplies agent reasoning through a provider adapter. Deterministic code enforces hard rules.

```mermaid
flowchart TB
  UI[Next.js operator workbench] --> API[FastAPI case and approval API]
  API --> G[LangGraph orchestrator]
  G --> L[Claude provider adapter]
  G --> M[MCP client]
  M --> T[MCP tools: orders, payments, shipping, tickets, policy, actions]
  T --> DB[(Synthetic store PostgreSQL)]
  G --> C[(PostgreSQL checkpoints and events)]
  API --> C
  UI -->|SSE run events| API
```

The model sees only role-appropriate tools. The MCP server rechecks customer scope and action authorization independently of prompts. The API never trusts a model-supplied approval or customer identity.

## Logical services

| Service | Owns | Does not own |
| --- | --- | --- |
| Web | Case intake, run timeline, evidence and approval UI | Agent decisions or tool credentials |
| API | Authenticated operator context, case lifecycle, approval endpoint, event stream | Payment-policy reasoning |
| Orchestrator | State transitions, parallel reads, budgets, checkpoint/interrupt/resume | Authorization enforcement inside tools |
| Agent provider | Typed proposals and critiques | Direct database writes |
| MCP server | Tool schemas, scoped reads, approved writes, receipts, idempotency | Free-form resolution writing |
| Verifier | Deterministic decision and action validation | Subjective confidence claims |

## Run graph

1. `intake`: validate case text, operator, customer, optional order. Create immutable case snapshot and run ID.
2. `triage`: identify issues and required records. Missing essential identity/order information routes to `clarify`.
3. `investigate` and `policy_research`: run concurrently after triage. Each returns findings with receipt/passage IDs.
4. `reconcile`: join findings; detect date, amount, customer, and status conflicts.
5. `skeptic`: required for monetary action, conflicting evidence, missing tool results, or a low evidence score; otherwise skip with a recorded reason. It may request at most one additional targeted read round.
6. `resolve`: produce a typed route and proposed actions from current evidence.
7. `verify`: code validates IDs, amounts, policy applicability, citations, tool receipts, permissions, budgets, and action preconditions. Failure can route to one repair attempt, then `clarify`/`escalate`.
8. `approval_interrupt`: for credit, refund, or message, persist an exact action proposal and pause. Resume only from API-validated approval/rejection.
9. `execute`: refresh action preconditions, call approved simulated tools with idempotency keys, then record receipts.
10. `complete`: finalize decision and trace. An unexpected error terminates in `failed` with no hidden action.

```mermaid
stateDiagram-v2
  [*] --> investigating
  investigating --> needs_clarification: missing identity or evidence
  investigating --> escalated: contradiction or budget exhausted
  investigating --> awaiting_approval: verified sensitive proposal
  investigating --> completed: supported informational answer
  awaiting_approval --> completed: approved and executed
  awaiting_approval --> investigating: rejected for revision
  awaiting_approval --> escalated: expired or precondition changed
  investigating --> failed: unexpected system error
  awaiting_approval --> failed: unexpected system error
```

## Typed state

The checkpointed graph state is data, not a transcript-only blob. Pydantic models and JSON Schema are generated from one backend source of truth.

| Field | Type | Rule |
| --- | --- | --- |
| `case_id`, `run_id`, `customer_id`, `operator_id` | Opaque IDs | Set by API; immutable in a run |
| `case_text`, `submitted_at` | String, UTC timestamp | Original request preserved |
| `order_id` | Optional ID | Must resolve to the selected customer |
| `status` | Enum | One of PRD case states |
| `issues` | List of typed issue labels | `late_delivery`, `duplicate_charge`, `refund_request`, `other` |
| `plan` | List of bounded investigation steps | No executable tool call embedded as text |
| `findings` | List of claims | Each has `claim_id`, `source_ids`, and uncertainty |
| `receipts` | Map of receipt ID to immutable tool response | Saved once; redact sensitive fields in exports |
| `policy_passages` | Map of passage ID to version/effective interval/text hash | Used for applicability checks |
| `objections` | List of skeptic objections | Each cites challenged claim and requested evidence |
| `decision` | Typed resolution or null | Only `verify` can mark it verified |
| `pending_actions` | Typed action payloads | Each has approval requirement and payload hash |
| `approval` | Server-issued record or null | Never model-authored |
| `budget` | Counters and deadline | Tool calls, model calls, repair rounds, cost estimate |
| `events` | Append-only event IDs | Full events live in event store |

### Decision schema

```json
{
  "route": "answer | clarify | escalate",
  "findings": [{"claim_id": "clm_...", "text": "...", "source_ids": ["rcpt_...", "pol_..."]}],
  "unresolved_questions": ["..."],
  "proposed_actions": [{"type": "issue_credit", "payload": {"order_id": "ord_...", "amount_cents": 1000, "currency": "USD"}}],
  "customer_draft": "...",
  "confidence_signal": "low | medium | high",
  "approval_required": true
}
```

`confidence_signal` is a review cue, not a probability. Numeric calibrated confidence is Phase 2 and must be backed by a separate calibration/test split.

## State ownership and durability

- API creates `case_id` and `run_id`; LangGraph uses `run_id` as its checkpoint/thread identity.
- Every node returns state updates rather than mutating shared objects. Concurrent investigators write to separate keys; `reconcile` merges them.
- Persist checkpoint before issuing an approval request. The API stores approval against the exact payload hash. Resume with the same run identity.
- An approval event is single use. A restart or retry may re-enter `execute`; idempotency in the MCP server prevents duplicate writes.
- Saved model and tool responses support read-only replay. Replay cannot issue operational writes.
- Event order uses monotonically increasing `sequence` per run and UTC timestamps for display.

## Control limits

Initial configurable defaults: at most 12 model calls, 20 tool calls, one skeptic follow-up round, one resolution repair, 90 seconds wall time, and a per-run model-spend ceiling. These are engineering defaults to tune with traces, not product performance claims. Exhaustion yields `escalated` with the reason and all gathered evidence.

Retry only temporary failures (`timeout`, `unavailable`, `rate_limited`) with bounded backoff. `forbidden`, `invalid_argument`, `not_found`, and policy conflict do not trigger blind retries. A failed read can lead to clarification/escalation; a failed write records an error receipt and never claims the action succeeded.

## Observability and trace events

Event types: `run_started`, `node_started`, `node_completed`, `tool_requested`, `tool_returned`, `claim_added`, `objection_added`, `verification_failed`, `decision_verified`, `approval_requested`, `approval_recorded`, `action_executed`, `run_completed`, `run_failed`.

Each event includes `run_id`, `sequence`, `node`, `timestamp`, `trace_id`, `schema_version`, and a safe payload. Tool events include duration, receipt ID, error code, and idempotency key when relevant. Model events include provider/model ID, token counts, duration, and estimated cost. The UI consumes these events without needing raw prompts or credentials.

## Architecture decisions

| Decision | Reason | Review trigger |
| --- | --- | --- |
| One workflow, several specialists | Clear responsibility and measurable handoffs | Agents duplicate work or add cost without accuracy gains |
| MCP as the only operational tool route | Central enforcement and audit | Tool contract or transport fails to support necessary actions |
| PostgreSQL checkpointing | Approval can pause across restarts | Local setup proves too heavy for reproducible demo |
| Deterministic final verifier | Hard requirements cannot depend on model agreement | A rule is inherently semantic and needs a separately evaluated check |
| Synthetic data only | Public, reproducible portfolio demo | Expansion to real integrations requires a new privacy/security design |

## Implementation exit criteria

The architecture is implemented when a seeded case survives API restart while awaiting approval; an approved action executes once despite retry; denied customer access never appears in model context; and the UI can replay the run from saved events. See [tool contracts](02-tool-and-api-contracts.md) and [evaluation](04-evaluation-specification.md).
