# Casework — Build Plan

**Status:** Implementation plan · **Version:** 0.1 · **PRD:** [Casework PRD](../CASEWORK_PRD.md)

## Delivery strategy

Build one demonstrable vertical slice first: the Maya case from intake through investigation, challenge, verification, approval, simulated store credit, and audit receipt. Generalize with seeded cases only after that path works. The two-week MVP in the PRD is an aggressive single-developer target; keep the core path and safety rules, and move polish or extra integrations to Phase 2 when necessary.

## Definition of MVP done

From a clean checkout, a reviewer can start local services, seed the fictional store, run the Maya case, inspect all agent/tool events, approve the exact $10 credit, reject the customer message, refresh the page, and see one credit receipt and no sent message. A keyless offline test suite passes. A live-model run and single-agent comparison can be reproduced with the reviewer’s own API key. The README reports actual outcomes and limits.

## Repository shape

```text
casework/
  apps/
    api/                 # FastAPI routes and auth context
    web/                 # Next.js workbench
  packages/
    agent/               # LangGraph state, nodes, routing, provider adapter
    contracts/           # Pydantic schemas and generated JSON Schema
    mcp_server/          # Tools, permissions, approvals, receipts
    policy/              # Ingestion, versioned retrieval, applicability
    evaluation/          # Fixtures, scorers, baseline, reports
  data/
    seed/                # Synthetic source data and policy text
    eval/                # Labels, split manifest, fixture generator
  tests/
    unit/
    integration/
    scenarios/
  docs/                  # These specifications, architecture diagram, demo guide
  reports/               # Generated; sanitized before publication
  docker-compose.yml
  Makefile
  .env.example
  README.md
```

The file layout may change with the framework, but responsibilities should remain separated. Tool authorization must not live in an agent prompt.

## Work packages and dependencies

| ID | Work package | Depends on | Acceptance |
| --- | --- | --- | --- |
| B01 | Scaffold API, web, DB, compose, formatting/type checks | None | One command starts health endpoints and UI shell; no credentials committed |
| B02 | Generate contracts and data model | B01 | IDs, money, policy intervals, actions, errors validate consistently in Python/TS |
| B03 | Seed fictional records and Maya case | B02 | Seed/reset reproducible; totals/FKs/policy intervals pass integrity checks |
| B04 | MCP read tools and scoped service context | B03 | Correct customer reads work; foreign IDs reveal no record |
| B05 | Policy retrieval and effective-date filter | B03 | Historical policy applies to Maya; current policy cannot justify her credit |
| B06 | Graph state and specialist read path | B04, B05 | Triage, investigator, policy, and skeptic yield cited findings with bounded calls |
| B07 | Typed resolution and deterministic verifier | B06 | Wrong amount, status, citation, version, or customer fails closed |
| B08 | Approval checkpoint, simulated credit/message writes, idempotency | B07 | Restart/refresh/retry cannot execute before approval or duplicate action |
| B09 | Inbox, timeline, decision, approval, audit UI | B06–B08 | Maya flow clear without raw logs; keyboard-accessible controls |
| B10 | Offline suite, baseline, live benchmark runner | B04–B08 | Fixed cases run without key; reports contain per-case failures and config hashes |
| B11 | Demo and release docs | B09, B10 | Clean checkout walkthrough and honest measured results |

## Suggested order by day

| Window | Focus | Reviewable checkpoint |
| --- | --- | --- |
| Days 1–2 | B01–B03: scaffold, schemas, seed | API and web start; Maya records inspectable |
| Days 3–4 | B04–B05: MCP reads, customer scope, policy versions | Tool demo exposes correct receipts and blocks foreign records |
| Days 5–6 | B06–B07: agents, graph, verifier | Case reaches a verified decision without side effects |
| Days 7–8 | B08–B09: persistence, approval, write tools, UI | End-to-end Maya demo survives restart and refresh |
| Days 9–10 | B10–B11: evaluation, baseline, failure fixes, docs | Reproducible report and clean-checkout demo |

Day 5 scope check: if the core graph is not producing a correct Maya decision, postpone `issue_refund`, semantic reranking, deployment, and UI animation. Preserve scoping, approvals, exact action checks, and traces. Do not cut the safety boundary to meet the date.

## Required tests by work package

- **B02–B03:** schema round-trip, money totals, policy interval overlap, fixture hash, forbidden real-data patterns.
- **B04:** scoped read success, foreign-customer denial, expired service context, malformed input, structured errors.
- **B05:** applicable/retired/future policy retrieval and event-date choice.
- **B06:** parallel findings merge, skeptic trigger, loop budget, transient retry, persisted state.
- **B07:** schema, receipt citations, amount/currency, settled versus pending authorization, unsupported claim blocking.
- **B08:** approval required, exact payload hash, expired/reused approval, changed precondition, idempotent retry, replay without writes.
- **B09:** loading, clarification, failure, approval rejected/expired, refresh, mobile layout, keyboard action path.
- **B10:** deterministic suite, single-agent baseline, paired comparison, report reproducibility.

These tests target real failure modes. Avoid adding tests that only repeat implementation details.

## Evaluations and release decision

The first public report uses the development/held-out split in [evaluation specification](04-evaluation-specification.md). Freeze prompts and graph settings before the held-out run. Report raw counts for the small 16-case held-out slice, all safety violations, latency/cost, and at least five failure analyses. Do not call confidence calibrated in MVP. The release is blocked by any cross-customer leak, approval bypass, duplicate write, or fabricated completed action.

## Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Too many model calls for a small case | Conditional skeptic, one challenge round, call and cost budgets, ablation report |
| Agent roles become cosmetic | Distinct tool scopes, separate typed outputs, visible handoffs, comparison with baseline |
| Policy retrieval finds a newer but inapplicable rule | Effective-date filter and verifier rule; targeted historical fixtures |
| Restart loses approval state | PostgreSQL checkpoint test across process restart |
| Same action executes twice | MCP-side idempotency key and unique DB constraint |
| Evaluations reward memorized templates | Split by template; keep labels out of prompts; publish limitations |
| Live-model results differ from offline fixtures | Keep separate reports; record provider/model/prompt versions |

## Phase 2 backlog

Only after MVP measurement: full refund tool, richer policy retrieval/reranking, an additional case domain, calibrated probability output, hosted demo, multi-operator permissions, production-grade authentication, and external integrations. Each addition needs its own eval cases and updated threat review.

## Completion evidence

Before marking the build complete, save:

1. A short demo recording or GIF of the Maya flow.
2. The end-to-end trace with receipt and approval IDs redacted for public display.
3. Keyless test result and live-model evaluation report.
4. A comparison table against the single-agent baseline.
5. A README with architecture, setup, controls, results, and known limitations.

See [architecture](01-architecture-and-agent-state.md), [contracts](02-tool-and-api-contracts.md), [data](03-synthetic-data-specification.md), [evaluation](04-evaluation-specification.md), and [UX](05-ux-flows-and-wireframes.md).
