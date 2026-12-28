import type { EventEnvelope } from "./api";
import type { StationId } from "./floor";

/**
 * A guided walkthrough of the recorded Maya run. Every step points at a real recorded event (found by what the event
 * says, not by a hard-coded position), so it stays correct if the recording is regenerated, and a step is simply
 * omitted if its event is not in the recording.
 */
export interface TourStep { title: string; text: string; station: StationId | null; cursor: number }

type Finder = (e: EventEnvelope) => boolean;
const text = (e: EventEnvelope) => String(e.payload?.text ?? "");

interface Spec { title: string; text: string; station: StationId | null; find: Finder | null; after?: boolean }

const SPECS: Spec[] = [
  { title: "The customer’s claim", station: null, find: null,
    text: "Maya says her order arrived four days late and she was charged twice, and asks for a refund and an email. Everything here is fictional, and no real money or message is ever sent." },
  { title: "Triage splits the request", station: "triage", find: (e) => e.type === "node_completed" && e.node === "triage",
    text: "Triage separates three issues (late delivery, a possible duplicate charge, a refund request) and plans which records to read. It has no tools and cannot write anything." },
  { title: "The investigator finds a pending authorization", station: "investigator",
    find: (e) => e.type === "claim_added" && e.node === "investigate" && /pending authorization/i.test(text(e)),
    text: "Reading the payments, the investigator finds one settled charge and a second payment that is only a pending authorization: a temporary hold, not a second charge. Each claim cites the receipt it came from." },
  { title: "The policy researcher checks which rule applies", station: "policy",
    find: (e) => e.type === "claim_added" && e.node === "policy_research" && /governs this order/i.test(text(e)),
    text: "Shipping policy changed on 2026-06-18, after Maya’s order, so the version in force when she ordered (v1) applies. The newer version is shown only as context and cannot support the decision. The investigator and the policy researcher ran at the same time." },
  { title: "The skeptic challenges the “double charge”", station: "skeptic",
    find: (e) => e.type === "objection_added" && e.node === "skeptic" && !e.payload?.resolved,
    text: "Before any money is proposed, the skeptic asks whether the second payment is really a charge. It asks for one fresh read of the payments." },
  { title: "The challenge is resolved by evidence", station: "skeptic",
    find: (e) => e.type === "objection_added" && e.node === "skeptic" && !!e.payload?.resolved,
    text: "The re-read confirms it is still a pending authorization with no settlement, so no duplicate-charge refund is proposed. The objection stays on the record next to the claim it challenged." },
  { title: "The verifier checks the proposal in code", station: "verifier",
    find: (e) => e.type === "decision_verified",
    text: "Deterministic code (no model) checks every id, amount, currency, citation and policy date, and that the payment-status wording is accurate. The proposed $10 credit passes; a wrong amount or an unsupported claim would stop here." },
  { title: "The lead reviews the exact action", station: "lead",
    find: (e) => e.type === "approval_requested",
    text: "Nothing happens yet. A human support lead is shown the exact action ($10.00 to this order, with the policy basis) and must approve or reject it. The approval is bound to that exact payload." },
  { title: "The credit is approved and executed (simulated)", station: "execute",
    find: (e) => e.type === "action_executed" && !!e.payload?.ok,
    text: "After approval the credit is recorded once, with an idempotency key and a receipt. It is a simulated action in a fictional store." },
  { title: "The message is rejected", station: "lead",
    find: (e) => e.type === "approval_recorded" && e.payload?.decision === "reject",
    text: "The lead rejects the customer message. Only the credit was executed, and the audit trail says exactly that: one action done, one rejected, nothing sent." },
];

export function buildTour(events: EventEnvelope[]): TourStep[] {
  const steps: TourStep[] = [];
  let last = -1;
  for (const spec of SPECS) {
    if (spec.find === null) { steps.push({ title: spec.title, text: spec.text, station: spec.station, cursor: 0 }); continue; }
    const i = events.findIndex((e, idx) => idx > last && spec.find!(e));
    if (i < 0) continue;
    last = i;
    steps.push({ title: spec.title, text: spec.text, station: spec.station, cursor: i + 1 });
  }
  return steps;
}
