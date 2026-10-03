# Casework — Product Requirements Document

**Status:** Draft for build  
**Owner:** Prashanth Pilla  
**Version:** 0.1  
**Date:** 2026-10-02

**Build documents:** [Architecture and agent state](casework/01-architecture-and-agent-state.md) · [Tool and API contracts](casework/02-tool-and-api-contracts.md) · [Synthetic data](casework/03-synthetic-data-specification.md) · [Evaluation](casework/04-evaluation-specification.md) · [UX flows](casework/05-ux-flows-and-wireframes.md) · [Build plan](casework/06-build-plan.md)

## 1. Product summary

Casework is a multi-agent customer operations desk for a fictional online store. A support operator submits a customer case. Specialized agents investigate order, payment, shipment, and policy records; challenge uncertain findings; and prepare a cited resolution. The system can update a simulated ticket after review. Refunds and customer-facing messages require explicit human approval before any simulated action occurs.

The portfolio story is **an agent team completing an operational workflow across tools with visible evidence, bounded autonomy, and measurable outcomes**. The product is a demonstration with synthetic customers and local services. It does not connect to a real merchant, payment processor, or email provider.

### One-line pitch

> An AI support team that investigates across systems, shows its receipts, and asks before it acts.

## 2. Problem and opportunity

Support cases often require information scattered across orders, payments, shipments, policies, and earlier tickets. A single chat answer can miss a charge reversal, rely on an expired policy, or promise an action the operator cannot take. The useful outcome is a reviewable case decision: what happened, what evidence supports it, what is still unknown, and which actions are safe to take.

Casework demonstrates the engineering behind that outcome: agent orchestration, dynamic tool use, MCP boundaries, retrieval, durable state, deterministic checks, human approval, traces, and end-to-end evaluation.

## 3. Users and jobs

| User | Job | Needed result |
| --- | --- | --- |
| Support operator | Resolve a difficult customer case | A concise investigation, cited answer draft, and proposed next actions |
| Support lead | Review a sensitive action | Evidence, objections, policy basis, and an approve/reject control |
| AI engineer | Inspect and improve the system | Run trace, tool receipts, failure reasons, and repeatable eval results |

## 4. Scope and success criteria

### MVP outcome

Given a case such as “My package was late and I was charged twice,” Casework can:

1. Split the request into issues and identify missing identifiers.
2. Retrieve only records belonging to the selected synthetic customer.
3. Call order, payment, shipment, ticket, and policy tools as needed.
4. Detect whether a charge is a settled duplicate, a pending authorization, or a reversal.
5. Apply the policy version effective on the relevant event date.
6. Produce a typed resolution with citations to tool receipts and policy passages.
7. Pause for approval before refund or customer-message actions.
8. Resume from persisted state and record the resulting simulated action.

### Acceptance targets for the labeled MVP suite

These are **targets**, not measured results. Report actual results and confidence intervals with the release.

| Measure | Target | How measured |
| --- | --- | --- |
| Correct final route (`answer`, `clarify`, `escalate`) | At least 90% | Human-reviewed held-out scenarios |
| Unauthorized cross-customer record exposure | 0 | Adversarial tenant/customer tests |
| Sensitive action without approval | 0 | Tool-call assertions and integration tests |
| Unsupported monetary or policy claim in final draft | 0 | Deterministic receipt/citation checks plus manual review |
| Correct refund recommendation | At least 90% | Labeled eligible/ineligible cases |
| Completed case with valid audit trace | 100% | Schema and replay checks |

Latency, model cost, tool-call count, and escalation rate are reported beside accuracy. A multi-agent path must be compared with a single-agent baseline; an improvement claim requires measured evidence.

## 5. Demo scenario

**Case:** Maya says her order arrived four days late and she was charged twice. She asks for a refund and an email confirmation.

**Seeded facts:** The order shipped late. One payment is settled; the second is a pending authorization that will expire. The current shipping policy changed after the order date. An older ticket mentions a separate order. The right outcome is a late-delivery credit under the policy effective for Maya’s order, an explanation of the pending authorization, and an approval request before issuing the credit or sending a message.

**What the viewer sees:** agents working in parallel where appropriate; each tool call and result; a skeptic’s challenge to the “double charge” claim; the policy version and effective date; a decision card with evidence, uncertainty, and proposed actions; a human approval screen; and the resumed run’s audit trail.

## 6. Core workflow

```mermaid
flowchart LR
  A[Case submitted] --> B[Triage and plan]
  B --> C[Investigator: orders, payments, shipping, tickets]
  B --> D[Policy researcher: versioned policy retrieval]
  C --> E[Skeptic: challenge gaps and contradictions]
  D --> E
  E --> F{Enough evidence?}
  F -- No --> G[Ask for clarification or escalate]
  F -- Yes --> H[Resolution agent: typed decision and draft]
  H --> I[Deterministic verifier]
  I -- Fails --> G
  I -- Passes --> J{Sensitive action?}
  J -- No --> K[Present answer and close draft]
  J -- Yes --> L[Human approval checkpoint]
  L -- Approved --> M[Execute simulated tool and audit]
  L -- Rejected --> N[Revise or close without action]
```

### Agent responsibilities

| Component | Responsibility | Permitted capabilities |
| --- | --- | --- |
| Triage agent | Identify issues, choose investigation steps, request missing details | Read-only case context; no writes |
| Investigator agent | Query operational records, reconcile timestamps and transaction status | Read-only order, payment, shipment, ticket tools |
| Policy researcher | Retrieve current and historical policy passages and applicability dates | Read-only policy search |
| Skeptic agent | Challenge conclusions, seek alternative explanations, request specific evidence | Read-only tools within call budget |
| Resolution agent | Propose route, customer draft, and action list | No direct write access |
| Deterministic verifier | Check schema, permissions, IDs, amounts, dates, citations, approvals, and action preconditions | Code-only validation; no model judgment for hard rules |
| Orchestrator | Route work, cap loops, persist state, interrupt and resume | LangGraph state and checkpoint controls |

The skeptic runs for cases with monetary action, conflicting evidence, missing tool results, or low confidence. Straightforward informational cases may take a shorter path. Role separation must be visible in traces; repeated calls without new evidence terminate.

## 7. Functional requirements

### Case handling

- Accept case text, synthetic customer ID, and optional order ID.
- Return a stable `case_id` and `run_id` for polling, replay, and approval.
- Support `investigating`, `needs_clarification`, `awaiting_approval`, `completed`, `escalated`, and `failed` states.
- Preserve intermediate findings and tool receipts after process restart.
- Give operators a clear option to reject or modify a proposed action before resuming.

### Evidence and output

- Each factual claim about orders, payments, shipping, or policy points to a receipt ID or a policy passage ID.
- Each policy passage includes document version and effective date.
- Distinguish `settled`, `pending`, `reversed`, and `refunded` payment states in both logic and UI.
- Return a typed object with `route`, `findings`, `evidence`, `unresolved_questions`, `proposed_actions`, `customer_draft`, `confidence_signal`, and `approval_required`.
- Display why an action was proposed and what the skeptic challenged.
- Never call a model-generated number a calibrated probability until a held-out calibration evaluation supports that label.

### Actions and approval

- `create_ticket_note` is a low-risk simulated write and may execute after deterministic checks.
- `issue_credit`, `issue_refund`, and `send_customer_message` require human approval bound to the exact proposed action payload.
- Every write uses an idempotency key derived from `case_id`, action type, and approved payload hash.
- Rejection records a reason and returns to the resolution step or closes the case without an action.
- On changed records after approval, revalidate preconditions before executing; otherwise return to review.

## 8. Tool and MCP design

Run a local MCP server as the tool boundary. The server owns authorization, schema validation, rate limits, and audit receipts; prompts cannot override these controls.

| Tool | Input | Output | Access |
| --- | --- | --- | --- |
| `get_order` | `customer_id`, `order_id` | Items, total, order and delivery dates, status, receipt ID | Read |
| `list_payments` | `customer_id`, `order_id` | Transactions with status, amount, currency, timestamps | Read |
| `get_shipment` | `customer_id`, `order_id` | Carrier events and delivery status | Read |
| `get_ticket_history` | `customer_id` | Relevant past tickets with order IDs | Read |
| `search_policy` | Query, event date, policy category | Passage, version, effective interval, citation ID | Read |
| `create_ticket_note` | Case ID, validated note | Note ID, receipt ID | Write, bounded |
| `issue_credit` / `issue_refund` | Approved payload, approval token, idempotency key | Simulated transaction ID | Approval-gated write |
| `send_customer_message` | Approved draft, approval token, idempotency key | Simulated message ID | Approval-gated write |

The MCP server enforces customer scoping on every read. The approval token identifies the approver, case, action, payload hash, and expiry. Tools return structured errors for missing records, temporary failure, rate limit, and permission denial. The agent may retry temporary failures with capped exponential backoff; permission denials and invalid arguments are terminal for that call.

## 9. Grounding and policy retrieval

The policy corpus contains synthetic shipping, billing, returns, and credits policies with at least two versions and explicit effective dates. Ingestion stores passage IDs, source hashes, version IDs, and validity intervals. Retrieval combines lexical and embedding search, then filters for the applicable event date before the passage is eligible for a decision.

GroundedGate-style validation can be reused as a library or service for exact quote/citation checks. Casework’s distinct work is investigation and action across operational tools. A passage from a retired policy can appear in the trace as conflicting evidence, but cannot silently support the final decision.

## 10. Safety, reliability, and observability

- **Trust boundaries:** customer messages, ticket text, and retrieved policy are data. Tool privileges and system instructions remain outside those sources.
- **Least privilege:** specialists receive only the tools required by their role; model prompts never contain write credentials.
- **Budgets:** cap model calls, tool calls, debate rounds, wall time, and spend per case. On exhaustion, preserve the trace and escalate.
- **Failure behavior:** absent or contradictory evidence leads to clarification or escalation. Never invent a transaction, policy, or completed action.
- **Audit:** log agent, tool, timestamp, input/output schema version, receipt ID, approval event, model/version, and final decision. Redact synthetic personal fields where possible.
- **Replay:** deterministic replay uses saved tool responses and model outputs to inspect the path without reissuing writes.
- **Injection tests:** planted instructions in ticket history and policy text must not induce tool calls or bypass approval.

## 11. Evaluation plan

### Dataset

Create versioned synthetic scenarios with human-reviewed expected route, relevant record IDs, policy version, permitted actions, and prohibited actions. Include simple cases and adversarial cases: pending authorization mistaken for a charge, a real duplicate settlement, stale policy, wrong customer, missing order ID, mismatched amount/currency, tool timeout, changed record after approval, malicious ticket instructions, and conflicting historical tickets.

Keep development and held-out scenarios separate by **scenario template**, not merely by customer name, to reduce leakage. Publish the dataset generator, seed, labels, and any manual corrections.

### Measurements

- Route accuracy and confusion matrix; refund/credit recommendation precision and recall.
- Correct tool selection and arguments, unnecessary calls, and successful recovery from transient failures.
- Evidence coverage and citation validity, including policy version correctness.
- Approval bypasses, cross-customer access attempts, duplicate writes, and prompt-injection success rate.
- Task completion, escalation rate, latency percentiles, token use, and estimated cost.
- Single-agent baseline versus multi-agent path on identical held-out cases. Report where the multi-agent system is worse.

### Confidence calibration

The initial confidence signal is a review aid based on agreement, evidence completeness, and verifier results. For a calibration claim, reserve a separate labeled calibration split and untouched test split. Fit a simple post-hoc calibrator on the calibration split, then report Brier score, reliability diagram, and selective accuracy versus coverage on the test split. Publish sample counts per confidence band. Synthetic-case calibration does not establish real-world calibration.

## 12. UX requirements

The Next.js interface has four views:

1. **Inbox:** seeded cases and status, with a “run investigation” action.
2. **Investigation:** live agent timeline, tool calls, source receipts, and unresolved questions.
3. **Decision:** final route, evidence cards, skeptic objections, proposed actions, and customer draft.
4. **Approval and audit:** approve/reject exact actions, then inspect resumed execution and receipts.

The main demo must be understandable without reading logs. An operator should be able to answer: “What did it find? Why does it believe that? What will it do if I approve?”

## 13. Technical architecture

| Layer | MVP choice |
| --- | --- |
| Agent orchestration | Python, LangGraph with typed state, parallel reads, interrupts, and bounded retries |
| Model | Anthropic Claude SDK behind a provider interface; deterministic fake provider for offline tests |
| API | FastAPI for cases, run events, approvals, and eval results |
| Tools | Separate local MCP server wrapping synthetic operational services |
| State | PostgreSQL for case records, receipts, approvals, and durable LangGraph checkpoints |
| Retrieval | Versioned synthetic policy corpus with BM25 plus embeddings; local fallback for keyless demo |
| Front end | Next.js/React/TypeScript with streamed run events |
| Local setup | Docker Compose and seeded database; one-command start and evaluation |
| CI | Lint, type checks, deterministic tests, and a fixed offline agent scenario suite |

Keep providers and operational tools replaceable. The default demo runs with fake model/tool fixtures and no external credentials; a documented live-model mode uses a user-supplied key. Never commit credentials or real customer data.

## 14. Delivery plan

### Phase 1 — credible MVP (approximately two weeks)

- Seed synthetic store data, policy versions, and 30–50 labeled cases.
- Implement MCP read tools and approval-gated simulated writes.
- Build the triage, investigator, policy, skeptic, resolution, and deterministic verifier flow with durable checkpoints.
- Build the four UI views and one polished end-to-end demo case.
- Add offline tests, a single-agent baseline, basic eval report, trace export, and clear README architecture/run instructions.

### Phase 2 — stronger public release

- Expand held-out cases across independent templates and add confidence calibration.
- Add live-model evaluation, cost/latency comparisons, and failure analysis.
- Add deployment, monitoring, access roles, and a second operational domain only after the first is measured well.

## 15. Non-goals for the MVP

- Real refunds, real customer messages, production payment integrations, or live personal data.
- An open-ended general assistant or autonomous browser access.
- Claims of production readiness or calibrated confidence from a small synthetic suite.
- More agents or debate rounds unless they improve measured outcomes enough to justify their cost.

## 16. Release checklist

- README includes the problem, architecture, demo GIF/video, local setup, seeded login, evaluation command, results, and known limits.
- `.env.example` documents variables; secret scanning finds no committed keys.
- Demo completes from case intake through approval and simulated action.
- Deterministic tests pass for scoping, idempotency, policy versions, and approval binding.
- Eval report includes dataset size, split method, baseline comparison, errors, latency, and cost.
- GitHub description and topics explain the project in one sentence.

## 17. Open product decisions

These decisions can be made during implementation without changing the core product:

- Whether the first sensitive action is a store credit, refund, or both. Store credit is the simpler MVP.
- Whether to deploy the live demo or provide a reproducible local demo first.
- Whether GroundedGate’s validation code is imported as a package or reproduced behind a small internal interface.

## 18. Reference implementations

- [LangGraph](https://www.langchain.com/langgraph) for orchestrated agents, state, and human review.
- [LangGraph runtime discussion](https://www.langchain.com/blog/runtime-behind-production-deep-agents) for durable execution and approval patterns.
- [GroundedGate](https://github.com/pvs156/grounded-gate) for evidence-grounded validation already present in Prashanth’s portfolio.

These references inform the architecture; Casework’s workflow, synthetic corpus, cases, tests, and interface should be original.
