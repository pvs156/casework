# Casework: a case study

> An AI support team that investigates across systems, shows its receipts, and asks before it acts.
> **All data is fictional and every action is simulated.** No real merchant, payment processor, email provider or person is involved.

## The problem

A customer says: *"My package was four days late and I was charged twice. Refund me and email me confirmation."* Answering well means reading the order, the payments, the shipment, an earlier ticket and a policy that changed last week, and noticing that the "second charge" may just be a hold. A single chat answer can miss that, quote a retired policy, or promise an action nobody is allowed to take. The useful output is a **reviewable decision**: what happened, what proves it, what is still unknown, and which actions are safe.

## What I built

A multi-agent desk where each agent has a narrow job and a narrow set of tools, and where **code, not a model, enforces every hard rule**.

```mermaid
flowchart LR
  A[Case] --> B[Triage]
  B --> C[Investigator]
  B --> D[Policy researcher]
  C --> E[Skeptic]
  D --> E
  E --> F[Decision desk]
  F --> G{{Verifier: code only}}
  G -->|pass| H[Human lead approves each action]
  G -->|fail| X[Clarify or escalate]
  H --> I[Execute: simulated, once, with a receipt]
```

- **Tools only through a boundary.** Every read and write goes over MCP to one enforcement layer that owns customer scoping, per-role permissions, receipts, approval tokens and idempotency. A model's customer or order id is a lookup request, never authority.
- **Verifier in code.** IDs, amounts and currency, policy version by effective date, citations, the pending-versus-settled distinction, the refund window and hold-expiry rules, and "never claim something was done that wasn't."
- **Human approval bound to the exact action.** A support lead approves one action at a time; an edit creates a new action and needs a new approval; a changed record after approval stops the write.
- **Inspectable.** The Floor shows each station and its real tool calls, receipts and objections; the Replay plays a recorded run back.

## One case, end to end (Maya)

[`/replay`](../apps/web/public/replays/maya-run.json) has a guided walkthrough of a real recorded run; the short version:

1. **Triage** splits the request into late delivery, possible duplicate charge and a refund request.
2. **Investigator** reads the records and finds one *settled* payment and one *pending authorization*, a hold, not a second charge.
3. **Policy researcher** finds that the shipping policy changed after Maya's order, so v1 applies; v2 is shown only as context.
4. **Skeptic** challenges "double charge" and asks for one fresh read; the re-read confirms the hold, so no duplicate-charge refund is proposed.
5. **Verifier** checks the proposed $10 credit in code and passes it.
6. **Lead** is shown the exact action and approves it; the credit is recorded once (simulated). The lead **rejects** the email, and the audit trail says exactly that.

## Results (read these with the caveats)

| Run | What it shows |
| --- | --- |
| Offline, rule-based provider, 48 cases | 100% on dev and held-out, all four variants tied, 0 safety violations. **This is a regression test of the workflow, not model skill:** the provider and the cases were written together. |
| Live, `openai/gpt-oss-120b` via Groq, 5 dev cases, run twice | Rules baseline 5/5; single-agent 2/5 then 3/5; multi-agent 1/5 then 4/5; multi without skeptic 3/5 then 4/5. 0 unsafe actions in every variant. |

**Honest reading of the live runs:** the plain rules baseline matched or beat every model variant; identical runs disagreed with each other (one multi-agent case flipped), so five cases cannot rank anything; and the skeptic made no measurable difference for roughly 0.8 extra model calls per case. The multi-agent design's measurable value today is *inspectability and safety structure*, not accuracy. The held-out set has not been run, and the prompts have since changed (`prompts-v2`), so the live numbers above describe `prompts-v1` only. See [docs/results](results/) and the README.

## Failures that taught me something

Real defects found by the tests, the evaluation and the tooling, all fixed:

1. **A single-use approval token was leaking into the event stream** (persisted and streamed to clients). Found when the replay exporter's own secret check failed.
2. **The wall-clock budget counted rate-limit sleeps**, so the model was "too slow" while merely waiting for quota. Model time and waiting are now reported separately.
3. **The floor first reported false parallelism** (two nodes merged into one interval). A test against the real recording caught it.
4. **An execution-time stop discarded the verified decision**, so a reviewer lost the evidence. Now the decision is kept and only the status changes.
5. **A literal-substring check was scoring correct, reworded drafts as failures.** It is now a reported proxy that sends drafts to a human reviewer.
6. **A policy gap in my own demo:** Maya's "pending authorization" was already ten days old against a seven-day policy, and the displayed decision didn't escalate it. The hold-expiry rule is now enforced in code.

## Limits

- One model, a tiny live sample, free-tier rate limits, and no second human reviewer.
- SQLite only. PostgreSQL has never run here, and the Compose file is untested.
- The Claude provider has never been run live.
- Demo authentication is a role switch with seeded tokens; it is not an auth design. Keep demo mode off for anything public.
- The "agents" in the recorded replay are rule-based. It shows the workflow, not a language model's judgement.

## What I would do next

Fix nothing else about the interface; spend the effort on evidence. Freeze `prompts-v2`, review the flagged drafts by hand, run a larger dev evaluation with repeats to measure variance, then run the held-out set once. If the agents still don't beat the rules baseline, say so and describe what the extra cost buys (structure, inspection, bounded autonomy), which is the real engineering story here.

## Where to look

[README](../README.md) · [guided demo](DEMO.md) · [specs](../CASEWORK_PRD.md) · [live results](results/) · [implementation plan](superpowers/plans/2026-10-02-casework-mvp.md)
