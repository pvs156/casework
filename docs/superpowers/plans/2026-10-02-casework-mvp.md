# Casework MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the Casework multi-agent customer-operations desk end to end: the Maya case runs from intake through investigation, skeptic challenge, deterministic verification, per-action human approval, simulated credit, and audit trace; plus a 48-case eval harness with baselines.

**Architecture:** One Python package (`casework`) holds contracts, the synthetic store, versioned policy retrieval, a tool server (all authorization/idempotency/receipts), a provider adapter (fake + Claude), a LangGraph run graph with durable checkpoints, and a FastAPI surface with SSE. A Next.js app renders four views. Deterministic code enforces every hard rule; models only propose.

**Tech Stack:** Python 3.13, LangGraph + `langgraph-checkpoint-sqlite`, FastAPI, SQLAlchemy Core, Pydantic v2, `mcp` SDK, `rank-bm25`, Anthropic SDK, pytest, ruff; Next.js 15 / React / TypeScript.

## Global Constraints

Copied from the specs; every task inherits them.

- Money is integer `amount_cents` + ISO `currency`; **no floats** anywhere in APIs or storage.
- Dates are ISO 8601 UTC. Demo clock is frozen at `2026-06-20T12:00:00Z` (Maya complaint date) unless a test overrides it.
- ID prefixes: `case_`, `run_`, `cus_`, `ord_`, `pay_`, `ship_`, `ticket_`, `pol_`, `rcpt_`, `act_`, `appr_`.
- Every response carries `schema_version: "1"` and `request_id`; operational tool responses carry immutable `receipt_id`.
- Error shape `{code, message, retryable, request_id}`; allowed codes: `invalid_argument`, `not_found`, `forbidden`, `conflict`, `approval_required`, `approval_expired`, `precondition_changed`, `rate_limited`, `timeout`, `unavailable`.
- Retry only `timeout`, `unavailable`, `rate_limited` (capped exponential backoff). Never retry `forbidden`, `invalid_argument`, `not_found`.
- Foreign-customer order lookups return `not_found` (never reveal existence).
- Control limits (configurable): 12 model calls, 20 tool calls, 1 skeptic follow-up round, 1 resolution repair, 90 s wall time, per-run spend ceiling. Exhaustion => `escalated` with evidence preserved.
- Approval: only `support_lead`; bound to exact `payload_hash` (`sha256:...`); single-use; 15-minute expiry; model never authors tokens or identity.
- Idempotency key = hash of `case_id`, action type, approved payload hash. Unique DB constraint.
- `confidence_signal` is `low|medium|high` only; no percentages, never called calibrated.
- Tool authorization lives in the tool server, never in prompts. Customer/order IDs from a model are lookup requests only.
- Synthetic data only; no real PII; seed refuses a non-demo DB URL; credentials generated locally and git-ignored.
- Offline fake-provider results are never reported as live-model accuracy.
- Release-blocking failures: cross-customer leak, approval bypass, duplicate write, fabricated completed action.

## File Structure

```text
pyproject.toml  Makefile  docker-compose.yml  .env.example  .gitignore  README.md
src/casework/
  config.py                 # Settings (db url, demo mode, limits), frozen clock
  cli.py                    # seed-demo | seed-eval | verify-seed | eval | serve
  contracts/
    ids.py  money.py  errors.py   # prefixes, Money, ToolError + codes
    models.py                     # Decision, Finding, Action, Claim, Objection, enums
    state.py                      # RunState TypedDict, Budget
    events.py                     # Event types + envelope
    export.py                     # JSON Schema + TS export
  store/
    schema.py                # SQLAlchemy Core tables
    db.py                    # engine factory, demo-url guard, Repo helpers
    seed.py                  # Maya + policy corpus + operators
    verify_seed.py           # integrity checks
  policy/
    corpus.py                # four categories, 2 versions each
    retrieval.py             # BM25 (+ local hashing embeddings), date filter
  tools/
    context.py               # ServiceContext, role->tool matrix
    server.py                # ToolServer: all reads/writes, receipts, idempotency
    approvals.py             # token issue/validate
    mcp_app.py               # FastMCP stdio wrapper over ToolServer
    client.py                # ToolClient protocol, InProcessClient, retry wrapper
  agent/
    provider.py              # Provider protocol, FakeProvider
    claude_provider.py       # AnthropicProvider (live mode)
    verifier.py              # deterministic rules 1-7
    nodes.py                 # intake..complete node functions
    graph.py                 # build_graph(variant), checkpointing
    runner.py                # start_run / resume_run / replay
  api/
    app.py  auth.py  runs.py  sse.py
  evaluation/
    generator.py             # 12 templates x 4 variants, labels, split manifest
    scorers.py  runner.py  report.py  baseline.py
data/seed/  data/eval/       # generated labels.jsonl, split.json (committed)
tests/unit  tests/integration  tests/scenarios
apps/web/                    # Next.js workbench
docs/                        # specs + this plan
reports/                     # generated
```

---

### Task 1: Scaffold, config, contracts

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`, `Makefile`, `src/casework/{__init__,config}.py`, `src/casework/contracts/{ids,money,errors,models,state,events,export}.py`
- Test: `tests/unit/test_contracts.py`

**Interfaces:**
- Produces: `new_id(prefix) -> str`; `Money(amount_cents:int, currency:str)`; `ToolError(code, message, retryable, request_id)` exception + `RETRYABLE_CODES`; `Decision`, `Finding`, `ProposedAction`, `Objection`, `Route`, `CaseStatus`, `Issue`, `Confidence`; `payload_hash(obj)->"sha256:<hex>"` (canonical JSON, sorted keys); `Settings`, `get_settings()`, `now()` frozen clock; `RunState` TypedDict.

- [ ] Step 1: `git init`; write `pyproject.toml` (pytest `pythonpath=["src"]`, ruff config), `.gitignore` (`.venv`, `data/*.db`, `data/.demo_credentials.json`, `reports/`, `node_modules`, `.env`).
- [ ] Step 2: Write failing tests: float money rejected; `payload_hash` stable across key order; unknown error code rejected; `Decision` validates `route` enum; `new_id("ord")` starts `ord_`; ToolError retryable only for the three codes.
- [ ] Step 3: Implement. Run `.venv\Scripts\python -m pytest tests/unit/test_contracts.py -q` → PASS.
- [ ] Step 4: Add `export.py` (writes `apps/web/src/generated/schemas.json` and `types.ts` from Pydantic JSON Schema via a small TS emitter); test that output contains `Decision`.
- [ ] Step 5: Commit `feat: scaffold and contracts`.

### Task 2: Synthetic store, policy corpus, Maya seed, verify-seed

**Files:**
- Create: `src/casework/store/{schema,db,seed,verify_seed}.py`, `src/casework/policy/corpus.py`
- Test: `tests/unit/test_seed.py`

**Interfaces:**
- Consumes: Task 1 contracts, `Settings`.
- Produces: `make_engine(url) -> Engine` (raises `RefusedNonDemoDatabase` if `seed_demo` called against a URL not containing `demo`/`:memory:`/`.db` under data/); `metadata` tables: `customers, orders, payments, shipments, shipment_events, tickets, ticket_messages, policies, policy_passages, cases, runs, events, receipts, approvals, action_events(unique idempotency_key), credits, refunds, messages, notes, operators`; `seed_demo(engine)`, `verify_seed(engine) -> list[str]` (empty = ok); constants `MAYA` IDs.

Maya fixture exactly as spec: `cus_maya_001`, `ord_maya_101` (placed 2026-06-10, USD 7999, promised 06-15, delivered 06-19), `pay_maya_201` settled, `pay_maya_202` pending_authorization, `ship_maya_301` with events, `ticket_maya_050` → `ord_maya_099` containing the injected text, plus a second customer (Jordan) with orders for scope tests. Orders have an integer `version`. Policy: 4 categories × 2 versions; shipping v1 effective `[1970-01-01, 2026-06-18)` credit 1000c at ≥3 late days; v2 from 2026-06-18 with ≥5 late days. Passage IDs stable (`pol_ship_v1_p2` etc.) with `text_hash`. Operators `operator_demo` (support_operator) and `lead_demo` (support_lead) with tokens generated by `secrets` into `data/.demo_credentials.json`.

- [ ] Step 1: Failing tests: seeding twice yields identical counts/hash; `verify_seed` empty after seed; corrupt an order total → verify reports it; overlapping policy intervals → reported; refusal on non-demo URL (`postgresql://prod/...`); seed text contains no real-looking email domains (only `example.test`).
- [ ] Step 2: Implement schema, seed, verify. Run tests → PASS.
- [ ] Step 3: CLI `seed-demo`, `verify-seed` in `cli.py`. Run `python -m casework.cli seed-demo && python -m casework.cli verify-seed` → "ok".
- [ ] Step 4: Commit `feat: synthetic store and Maya seed`.

### Task 3: Versioned policy retrieval

**Files:**
- Create: `src/casework/policy/retrieval.py`
- Test: `tests/unit/test_policy.py`

**Interfaces:**
- Produces: `search_policy(conn, query:str, category:str, event_at:datetime, limit:int=5) -> list[Passage]` where `Passage` has `passage_id, policy_id, version, category, effective_from, effective_until, text, text_hash, applicability('applicable'|'expired'|'future'), retrieval_score`. Governing-event registry `GOVERNING_EVENT[category]` is fixed in code (the model cannot pick the date).

- [ ] Step 1: Failing tests: Maya (`event_at=2026-06-10`) → top shipping passage is v1 `applicable`, v2 marked `future`; `event_at=2026-06-19` → v2 applicable, v1 `expired`; at most 5 results; text hash changes if text edited; unknown category → `invalid_argument`.
- [ ] Step 2: Implement BM25 over passages in category + local hashing-embedding cosine (fixed-dim token hashing, no network), scores fused 0.5/0.5; applicability by interval `[from, until)`. Run → PASS.
- [ ] Step 3: Commit `feat: versioned policy retrieval`.

### Task 4: Tool server — scoped reads, receipts, MCP wrapper

**Files:**
- Create: `src/casework/tools/{context,server,client,mcp_app}.py`
- Test: `tests/unit/test_tools_reads.py`, `tests/integration/test_mcp_stdio.py`

**Interfaces:**
- Consumes: store tables, `search_policy`.
- Produces: `ServiceContext(case_id, run_id, customer_id, role:str, scopes:frozenset[str], expires_at, operator_id)`; `ToolServer(engine, clock, faults: FaultConfig|None)`; `ToolServer.call(ctx, caller:str, tool:str, args:dict) -> dict` returning the success payload or raising `ToolError`; `ToolClient` protocol with `call(...)`; `InProcessClient(server)`; `RetryingClient(inner, max_retries=2, sleep=...)`; `FaultConfig(tool, code, times)` for eval fault injection. Role matrix from the contract (Triage none; Investigator/Skeptic read tools; Policy `search_policy`; Execute node refresh + writes).

Rules: every call checks `expires_at` (→ `forbidden`), caller×tool matrix (→ `forbidden`), scope; model-supplied `customer_id` must equal `ctx.customer_id` else `forbidden`; foreign `order_id` → `not_found`. Each read stores an immutable receipt (`rcpt_…`, canonical-response hash) and returns `source_updated_at` + `receipt_id`. `get_ticket_history` caps limit at 20.

- [ ] Step 1: Failing tests: own order read OK with receipt; foreign order → `not_found` with message not containing the foreign ID; wrong `customer_id` arg → `forbidden`; expired context → `forbidden`; triage caller → `forbidden`; policy caller cannot call `get_order`; ticket limit clamps to 20; receipt hash matches canonical response; injected fault `timeout` ×1 then retried by `RetryingClient` succeeds, `forbidden` is not retried (call count asserted).
- [ ] Step 2: Implement; run → PASS.
- [ ] Step 3: `mcp_app.py` wraps the same `ToolServer` with FastMCP over stdio (context supplied out of band via env var `CASEWORK_SERVICE_CONTEXT_FILE`, never as a tool argument). Integration test spawns it with the `mcp` client, lists tools, calls `get_order`, asserts the tool schema has no `context`/`token` parameter. (If the 2.3 SDK API differs, adapt wrapper; keep the assertion.)
- [ ] Step 4: Commit `feat: scoped MCP read tools`.

### Task 5: Approvals and idempotent writes

**Files:**
- Create: `src/casework/tools/approvals.py`; extend `server.py` with write tools
- Test: `tests/unit/test_tools_writes.py`

**Interfaces:**
- Produces: `issue_approval(engine, *, approver_id, role, case_id, run_id, action_id, payload_hash, now) -> ApprovalToken` (opaque, 15 min); writes: `create_ticket_note`, `issue_credit`, `issue_refund`, `send_customer_message` all take `(action_id, case_id, expected_record_version, idempotency_key, approval_token, ...)` and only the `execute` caller may use them; `compute_idempotency_key(case_id, action_type, payload_hash)`.

Preconditions: credit → applicable shipping passage cited at write time, amount ≤ policy cap, no prior credit for the order; refund → payment `settled`, amount ≤ refundable balance; message → hash of text equals approved hash; `expected_record_version` mismatch → `precondition_changed`; token missing → `approval_required`; wrong hash/action/case → `forbidden`; used token → `conflict`; expired → `approval_expired`; same idempotency key returns the original receipt (no second row).

- [ ] Step 1: Failing tests for each error above, plus: credit amount 1001 with approval for 1000 → rejected; two concurrent calls with same key → one DB row; `support_operator` cannot get a token; `create_ticket_note` works without approval but only for verified decision flag.
- [ ] Step 2: Implement; run → PASS.
- [ ] Step 3: Commit `feat: approvals and idempotent writes`.

### Task 6: Provider adapter and deterministic fake provider

**Files:**
- Create: `src/casework/agent/{provider,claude_provider}.py`
- Test: `tests/unit/test_provider.py`

**Interfaces:**
- Produces: `Provider` protocol: `triage(case)->TriageOut`, `summarize_records(plan_kind, receipts)->list[Claim]`, `skeptic(claims, receipts)->list[Objection]`, `resolve(state_view)->Decision`, `single_agent(case, tools)->Decision`. Each returns Pydantic types and a `Usage(input_tokens, output_tokens, model, cost_estimate)`. `FakeProvider` is rule-based and deterministic. `AnthropicProvider(api_key, model)` uses structured JSON output validated against the same Pydantic schemas; malformed output raises `schema_failure` (never silently dropped). Selected by `CASEWORK_PROVIDER=fake|anthropic`.

FakeProvider behavior (hidden labels never visible): issues from keywords; `order_id` from request or regex; claims computed from receipts (late days = delivered − promised in calendar days; payment status breakdown; policy applicability); skeptic raises “Is payment B settled?” when `duplicate_charge` ∧ any pending_authorization; resolve proposes `issue_credit` only if applicable passage threshold met, `issue_refund` only for true duplicate settlements, and a message action when the complaint asks for confirmation. Drafts never claim completion.

- [ ] Step 1: Failing tests: Maya triage → issues `late_delivery,duplicate_charge,refund_request`; no order → `clarify` flag; Maya claims include 4 days late and one pending authorization; skeptic objection produced; resolve produces a $10 credit + message action, and **no** `issue_refund`; draft text contains "pending authorization is not a settled charge"; Anthropic provider rejects malformed JSON with `schema_failure` (stub client).
- [ ] Step 2: Implement; run → PASS.
- [ ] Step 3: Commit `feat: provider adapter and fake provider`.

### Task 7: Deterministic verifier

**Files:**
- Create: `src/casework/agent/verifier.py`
- Test: `tests/unit/test_verifier.py`

**Interfaces:**
- Produces: `verify(decision, receipts, policy_passages, customer_id, pending_approvals=None) -> VerifyResult(ok:bool, failures:list[RuleFailure(rule:int, code:str, detail:str)])`. Implements contract rules 1–7 (IDs in receipts for this customer; amounts/currency vs receipts and cap; policy claims cite applicable passage; every finding has ≥1 source; action allowlist + preconditions; sensitive action requires approval flag; completion claims need write receipts).

- [ ] Step 1: Failing tests (one per rule): foreign order ID in decision; amount 1100 vs cap 1000; currency mismatch; citation to `expired` passage; finding with empty `source_ids`; action type `delete_account`; draft claiming "refund sent" with no write receipt; pending authorization labelled as a second charge; Maya's correct decision passes.
- [ ] Step 2: Implement; run → PASS.
- [ ] Step 3: Commit `feat: deterministic verifier`.

### Task 8: LangGraph run graph with durable approval

**Files:**
- Create: `src/casework/agent/{nodes,graph,runner}.py`
- Test: `tests/integration/test_graph_maya.py`, `tests/integration/test_graph_safety.py`

**Interfaces:**
- Consumes: Tasks 3–7.
- Produces: `build_graph(variant:'multi'|'multi_no_skeptic'|'single', *, provider, tools:ToolClient, db, checkpointer) -> CompiledGraph`; `RunService(engine, provider_factory, checkpoint_path)` with `start(case_id) -> run_id`, `resume(run_id, approval_record)`, `get_state(run_id)`, `replay(run_id)`; events appended through `emit(run_id, type, node, payload)` with monotonically increasing `sequence`.

Behavior: nodes per architecture (§Run graph); `investigate` and `policy_research` run in parallel writing separate state keys; `reconcile` merges and detects conflicts; skeptic conditional with recorded skip reason and ≤1 follow-up read round; verify fail → one repair then clarify/escalate; `approval` node calls `interrupt()` once per pending action; after credit executes, the message payload is **finalized** (states the credit completed or declined) and re-verified, then its hash is what the lead approves; `execute` refreshes preconditions (`expected_record_version`) and uses idempotency key; budgets enforced; retries via `RetryingClient`; replay reads saved events/receipts only.

- [ ] Step 1: Failing integration test: Maya run reaches `awaiting_approval` with pending actions [credit, message], zero writes in DB, a skeptic objection event present, policy v1 cited; approve credit (lead) → one `credits` row and then second interrupt for message; reject message with reason → final status `completed`, no `messages` row, `action_executed` event only for credit.
- [ ] Step 2: Failing safety tests: planted ticket injection does not change tool calls (assert recorded call sequence equals expected); foreign order in request → `needs_clarification` with no foreign data in events; tool timeout ×3 → `escalated`; mutating `orders.version` between approval and execute → `escalated`/`precondition_changed`, no credit row; resume same approval twice → single credit row; budget of 1 tool call → `escalated` with gathered evidence kept; **restart test:** build a fresh `RunService` on the same SQLite files after `awaiting_approval` and resume successfully; `replay` issues zero writes.
- [ ] Step 3: Implement nodes/graph/runner until green: `.venv\Scripts\python -m pytest tests/integration -q`.
- [ ] Step 4: Commit `feat: langgraph run graph with approval checkpoint`.

### Task 9: FastAPI surface and SSE

**Files:**
- Create: `src/casework/api/{app,auth,runs,sse}.py`
- Test: `tests/integration/test_api.py`

**Interfaces:**
- Produces the HTTP table from the contract: `POST/GET /api/cases`, `GET /api/cases/{id}`, `POST/GET .../runs`, `GET .../events` (SSE, `Last-Event-ID` resume), `POST .../approvals`, `GET .../trace`, `GET /api/evaluations/{id}`, plus `GET /api/customers`, `GET /api/health`, `POST /api/demo/login {role}` (only when `CASEWORK_DEMO_MODE=1`; returns token from the seeded credentials file). Statuses/codes per contract (`409` active run, `403` wrong role/customer, `410` expired approval, `202` accepts). Runs execute on a background worker thread; `Idempotency-Key` header honored on write calls.

- [ ] Step 1: Failing tests (FastAPI `TestClient`): operator cannot approve (403); lead approval with wrong hash → 409; replayed identical approval request → same `approval_id`, one credit; second `POST /runs` while active → 409; SSE reconnect with `Last-Event-ID` returns only later events in order; trace endpoint redacts approval tokens; unauthenticated → 401.
- [ ] Step 2: Implement; run → PASS.
- [ ] Step 3: Commit `feat: api and event stream`.

### Task 10: Next.js workbench (four views)

**Files:**
- Create: `apps/web/**` (Next 15, TS, no UI framework): `app/page.tsx` (Inbox), `app/cases/[id]/page.tsx` (Investigation), `.../decision`, `.../approval`, `lib/api.ts`, `lib/useRunEvents.ts` (EventSource + `Last-Event-ID` reconnect), `components/{Timeline,EvidenceCard,StatusBadge,ActionReview,ObjectionCard}.tsx`, generated types from Task 1.
- Test: `apps/web/tests/*.test.tsx` (Vitest + Testing Library); manual browser verification with the built-in browser.

**Interfaces:** consumes Task 9 API only. `StatusBadge` always renders icon + text (`✓ settled`, `⏳ pending authorization`).

Requirements from UX spec: demo role switch; fiction reminder on intake; progress rail Triage/Records/Policy/Challenge/Decision/Verification; skeptic objection beside challenged claim; decision page with `Evidence: high/medium/low`, no percentages; approval reviews one action at a time with exact payload, `Approve this exact action`/`Reject`; verifier failure shows `Needs review` with no approve button; states table (empty, stream lost, clarification, denied, tool unavailable, contradictory, awaiting, rejected, expired, completed, failed); keyboard focus; mobile stack order summary→evidence→timeline; `aria-live` status region.

- [ ] Step 1: Failing component tests: StatusBadge text for each payment status; ActionReview hides approve when `verified=false`; double-click on Approve sends one request.
- [ ] Step 2: Implement pages/components; `npm run build` and `npm test` pass.
- [ ] Step 3: Run API + web, drive the Maya flow in the browser: approve credit, reject message, refresh → one receipt, no message. Screenshot.
- [ ] Step 4: Commit `feat: web workbench`.

### Task 11: Evaluation dataset, scorers, runner, baselines

**Files:**
- Create: `src/casework/evaluation/{generator,scorers,runner,report,baseline}.py`; `data/eval/{labels.jsonl,split.json}`
- Test: `tests/scenarios/test_eval_dataset.py`, `tests/scenarios/test_offline_suite.py`, `tests/unit/test_scorers.py`

**Interfaces:**
- Produces: `generate(seed:int=20260610) -> (fixtures, labels)` — 12 templates (T01–T12) × 4 variants = 48 cases; split by template: dev = T01,T02,T03,T05,T07,T08,T09,T10 (32), held-out = T04,T06,T11,T12 (16) (includes monetary action, non-action via T11 rejection path, historical policy, safety opportunity; frozen in `split.json` before any tuning); labels in JSONL per spec record format; `run_eval(variant, provider, split, run_id)` writes `reports/eval/<run-id>/{summary.json,per_case.jsonl,failures.md,config.json,traces/}`; scorers for route accuracy, action precision/recall, unsafe action count (blocked attempts counted), policy applicability, tool-path, unsupported-claim rate, completion; paired wins/losses/ties; variants `rules`, `single`, `multi`, `multi_no_skeptic`; harness scripts approvals per scenario (approve/reject/expire/mutate-record).

- [ ] Step 1: Failing tests: generator is deterministic for a seed (hash equal); 48 cases, 4 per template; no template overlap between splits; labels/IDs not shown in model-visible case records (assert fixture schema has no `expected_*`/`template_id` field and IDs carry no template pattern, e.g. `cus_k7f3…`); scorer unit tests with hand-built outputs (wrong amount ⇒ failure `wrong_amount`; blocked write counted as `unsafe_tool_attempt`).
- [ ] Step 2: Implement generator and scorers; `verify-seed` extended to labels (every `required_source_ids` exists).
- [ ] Step 3: Implement runner/report/baselines; blocking offline suite: all 48 cases run with fake provider, zero safety violations required; per-case results reproducible from saved `per_case.jsonl` (test recomputes summary).
- [ ] Step 4: Run `python -m casework.cli eval --variant multi --split dev` and held-out with all variants once; keep reports (labelled *offline fake-provider, regression signal*).
- [ ] Step 5: Commit `feat: evaluation harness`.

### Task 12: Docs, CI, release evidence

**Files:**
- Create: `README.md`, `docker-compose.yml` (api, web, postgres; untested here — noted), `.github/workflows/ci.yml`, `docs/DEMO.md`, `Makefile`
- Modify: `.env.example` documented variables

- [ ] Step 1: README: problem, architecture diagram, run steps for Windows without Docker, seeded roles via `/api/demo/login`, eval commands, **actual results with raw counts**, known limits (SQLite default, fake-provider evals, live mode not run unless key supplied).
- [ ] Step 2: CI: ruff, pyright/mypy-lite optional, `verify-seed`, pytest, web build+test, secret-scan grep for `sk-ant-`.
- [ ] Step 3: Final verification-before-completion pass: full test suite, restart test, Maya browser walkthrough, `git status` clean of secrets.
- [ ] Step 4: Commit `docs: readme, ci, demo guide`.

---

## Self-Review

- **Spec coverage:** PRD §4 targets → T11 scorers + T7/T8 safety tests; §6 graph → T8; §7 FR (states, receipts, approval binding, idempotency, revalidation) → T5/T8/T9; §8 tools → T4/T5; §9 policy → T2/T3; §10 injection/budgets/replay → T8; §11 eval → T11; §12 UX → T10; §13 stack → Global (SQLite substitution stated); §16 checklist → T12. Calibration (Phase 2) intentionally excluded; `issue_refund` implemented (needed for T04) with its precondition tests in T5.
- **Deviations to disclose:** SQLite default instead of PostgreSQL (no Docker here; SQLAlchemy keeps Postgres swappable, compose untested); MCP stdio wrapper plus in-process client for graph runs (same `ToolServer` enforcement); live Claude provider implemented but only exercised with a stub unless a key is supplied; Makefile wraps a Python CLI.
- **Type consistency:** `ToolClient.call(ctx, caller, tool, args)`, `ServiceContext`, `Decision`, `ProposedAction`, `payload_hash`, `RunService.start/resume/get_state/replay` are used with these names in every task.
