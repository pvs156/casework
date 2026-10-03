# Casework — UX Flows and Wireframes

**Status:** Build specification · **Version:** 0.1 · **PRD:** [Casework PRD](../CASEWORK_PRD.md)

## Experience goal

An operator should understand a case in under a minute: **what happened, what evidence supports it, what remains uncertain, and what will happen after approval**. The interface shows the agents' work as a concise timeline and source cards, not a wall of internal reasoning. The UI never presents a proposed action as completed.

## Navigation and roles

Desktop navigation: `Inbox` → `Case investigation` → `Decision` → `Approval / audit`. A local demo role switch distinguishes support operator from support lead. The role switch is a demo control, not a production authentication design.

| Role | Can see | Can do |
| --- | --- | --- |
| Support operator | Cases assigned to selected synthetic customer, traces, decision drafts | Start investigation, provide clarification, reject/revise draft |
| Support lead | Same plus pending sensitive actions | Approve/reject an exact action |
| Viewer/demo | Seeded read-only case and saved trace | Explore completed example without keys |

## Flow A — new case to investigation

1. Operator selects synthetic customer, optionally selects an order, and enters the complaint.
2. The form displays a plain-language reminder that the dataset is fictional.
3. `Investigate` creates a case/run, navigates to the run page, and subscribes to events.
4. A progress rail shows `Triage`, `Records`, `Policy`, `Challenge`, `Decision`, `Verification`.
5. If customer/order identity is insufficient, the run shows a targeted clarification request and stops calling tools until answered.

### Inbox wireframe

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Casework                                      Demo: operator ▾       │
├───────────────────┬─────────────────────────────────────────────────┤
│ Inbox             │ Customer: [Maya Chen ▾]  Order: [Optional ▾]   │
│ Awaiting approval │ Complaint                                     │
│ Completed         │ [ My package was late and I was charged... ]   │
│                   │                          [Investigate case]     │
│                   ├─────────────────────────────────────────────────┤
│                   │ CASES  Status   Customer  Issues      Updated   │
│                   │ 1042   Review   Maya      2 issues    2m ago   │
│                   │ 1041   Done     Jordan    Shipment    Yesterday │
└───────────────────┴─────────────────────────────────────────────────┘
```

## Flow B — live investigation

The run page streams events in order and reconnects using the last event ID. Show tool name, duration, source, result summary, and receipt ID. Keep raw JSON behind a disclosure control. A visible “why this tool?” label connects each call to a plan step. The skeptic’s objection appears next to the claim it challenges; it is not shown as a generic chat message.

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Case #1042 · Maya Chen                         Investigating ●      │
│ Late delivery + possible duplicate charge                          │
├─────────────────────────────────┬───────────────────────────────────┤
│ AGENT TIMELINE                  │ EVIDENCE                         │
│ ✓ Triage: 2 issues             │ Order #101 · placed Jun 10      │
│ ✓ Investigator: get_order      │ Promised Jun 15 · arrived Jun 19 │
│ ✓ Investigator: list_payments  │ Payment A: settled $79.99       │
│ ✓ Policy: search_policy        │ Payment B: pending $79.99       │
│ ! Skeptic: Is B settled?       │ Shipping policy v1 · applies    │
│ ✓ Investigator: confirmed B    │ [View receipt] [View passage]   │
│ ○ Resolution                  │                                   │
└─────────────────────────────────┴───────────────────────────────────┘
```

The interface labels `pending_authorization` distinctly from `settled` with both text and icon; color alone is insufficient. A failed tool call displays its error and whether a retry is in progress. Budget exhaustion, permission denial, and unavailable records are visible terminal reasons.

## Flow C — decision review

The decision page leads with the route and a two-sentence summary, then findings with source links, unresolved questions, skeptic objections, proposed actions, and a customer draft. Each monetary claim opens the exact source record. Each policy claim opens the version and effective interval. The `confidence_signal` appears as `Evidence: high/medium/low` with an explanation; the UI does not display a percentage in MVP.

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Recommendation: ANSWER + REQUEST APPROVAL                           │
│ One settled charge; the second is pending. Delivery was 4 days late.│
│ Evidence: HIGH  ·  4 records checked  ·  Policy v1 applies          │
├─────────────────────────────────────────────────────────────────────┤
│ Findings                          │ Challenge resolved              │
│ ✓ Delivery 4 days late [Order][Ship] │ “Double charge?”            │
│ ✓ Pending auth, not settled [Payments]│ No second settlement found  │
│ ✓ $10 credit eligible [Policy v1]  │                               │
├─────────────────────────────────────────────────────────────────────┤
│ Proposed actions                                                     │
│ 1. Issue $10 store credit to order #101       Approval required      │
│ 2. Send customer explanation                   Approval required      │
│ [Review actions]   [See full trace]                                 │
└─────────────────────────────────────────────────────────────────────┘
```

If verifier checks fail, show `Needs review` with the precise failed rule, and do not render a usable approval button. A draft can be read, but it is labeled unverified and cannot be sent.

## Flow D — approval and execution

Sensitive actions are reviewed **one at a time**, each with type, target, amount or exact message text, policy basis, record versions, and expected effect. `Approve` and `Reject` are explicit buttons. The lead can add a comment. Editing an amount or message creates a new proposed payload and runs verification again; it invalidates any prior approval.

```text
┌─────────────────────────────────────────────────────────────────────┐
│ Review action 1 of 2: ISSUE STORE CREDIT                            │
│ Order #101 · Maya Chen · USD 10.00                                   │
│ Basis: Shipping policy v1, §2 · 4 days beyond promise               │
│ Current order version: 7 · Action ID: act_...                       │
│                                                                     │
│ [Reject]                                  [Approve this exact action]│
└─────────────────────────────────────────────────────────────────────┘
```

After approval, the page shows `Executing`, then either `Completed` with simulated receipt ID or `Needs fresh review` if a precondition changed. An approval response never says “refund sent” until the write tool returns success. Repeated clicks and browser refreshes must not duplicate the action.

## Required interface states

| State | User-facing behavior |
| --- | --- |
| Empty inbox | Offer seeded demo cases and case creation |
| No order ID | Ask for it or explain that the agent will search only within selected customer scope |
| Loading/stream lost | Show last persisted event and reconnect; no invented progress |
| Clarification needed | Present a specific question and pause; preserve work completed |
| Permission denied | Show a scoped-access explanation without revealing the foreign record |
| Tool unavailable | Show affected source, retries, and whether the case escalated |
| Contradictory evidence | Place conflicting records side by side and mark unresolved |
| Awaiting approval | Show exact action payload and who may approve it |
| Approval rejected | Preserve rejection reason and show no action executed |
| Approval expired | Ask for renewed review; do not silently execute |
| Completed | Show actual action receipts and downloadable redacted trace |
| Failed | Show a safe error ID and trace for debugging, without secrets |

## Responsive and accessibility requirements

- Desktop uses timeline/evidence side by side; mobile stacks decision summary, evidence, then timeline.
- All actions have visible text labels, keyboard access, focus states, and confirmation feedback.
- Run updates use accessible status regions without announcing every token or overwhelming screen readers.
- Source IDs, statuses, and policy versions are readable without relying on color.
- Monetary amounts use locale formatting in UI but remain integer cents in APIs.
- The approval screen keeps the exact action visible while the operator decides.

## Prototype acceptance

With the Maya fixture, a first-time viewer can identify the two payment statuses, understand why the historical policy applies, find the skeptic’s resolved objection, and approve only the $10 credit while rejecting the message. A refreshed browser shows the same final receipts and no duplicate action. See [contracts](02-tool-and-api-contracts.md) and [build plan](06-build-plan.md).
