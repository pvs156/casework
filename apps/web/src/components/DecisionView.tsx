"use client";

import Link from "next/link";
import { REPLAY_ONLY, type EventEnvelope, type Run } from "@/lib/api";
import { ACTION_LABEL, formatMoney, reasonText } from "@/lib/format";
import { statusLabel } from "./StatusBadge";

const HEADLINE: Record<string, string> = {
  answer: "ANSWER", clarify: "ASK FOR CLARIFICATION", escalate: "ESCALATE FOR REVIEW",
};
const EVIDENCE_WHY: Record<string, string> = {
  high: "Order, payments and shipment were retrieved, every challenge was resolved and all deterministic checks passed.",
  medium: "Some expected records are missing or fewer sources back the findings. Read the evidence before approving.",
  low: "There is conflicting evidence, an unresolved challenge or a failed check. A lead should look closely.",
};

function claimText(run: Run, events: EventEnvelope[], id: string): string {
  const f = run.decision?.findings?.find((x) => x.claim_id === id);
  if (f) return f.text;
  const e = events.find((x) => x.type === "claim_added" && x.payload.claim_id === id);
  return e ? e.payload.text : "";
}

export function SourceChips({ ids }: { ids: string[] }) {
  return <span className="chips">{ids.map((s) => <a key={s} className="chip" href={`#${s}`}>{s}</a>)}</span>;
}

export function summaryLine(run: Run): string {
  const d = run.decision;
  if (!d) return "";
  return d.summary || "";
}

export function DecisionView({ run, events }: { run: Run; events: EventEnvelope[] }) {
  const d = run.decision;
  if (!d) return <p className="muted">No decision yet. {run.status === "investigating" ? "The agents are still working." : "Start an investigation first."}</p>;
  const failures = d.verify_failures ?? [];
  const needsReview = !d.verified && d.route === "escalate" && failures.length > 0;
  const actions = d.proposed_actions ?? [];
  const reads = run.receipts.filter((r) => ["get_order", "list_payments", "get_shipment", "get_ticket_history"].includes(r.tool));
  const pol = Object.values(run.passages).find((p) => p.applicability === "applicable" && p.category === "shipping_credit");
  const headline = d.route === "answer" && actions.some((a) => a.approval_required) ? "ANSWER + REQUEST APPROVAL" : HEADLINE[d.route];
  const signal = d.confidence_signal ?? "low";

  return (
    <div className="decision">
      <section className="card hero" aria-labelledby="rec">
        <h2 id="rec">Recommendation: <span className="calm-caps">{headline}</span></h2>
        {needsReview && <p className="banner banner-bad" role="alert"><strong>Needs review.</strong> Failed rule{failures.length > 1 ? "s" : ""}: {failures.map((f) => `rule ${f.rule} (${f.code}): ${f.detail}`).join("; ")}</p>}
        <p className="lead-text">{d.summary || reasonText(run.terminal_reason)}</p>
        {d.verified && (
          <p>
            <span className={`badge badge-${signal === "high" ? "ok" : signal === "medium" ? "warn" : "bad"}`}>Evidence: {signal.toUpperCase()}</span>{" "}
            {reads.length} records checked{pol ? `, policy version ${pol.version} applies` : ""}.
          </p>
        )}
        {d.verified && <p className="small muted">{EVIDENCE_WHY[signal]} This is a review cue, not a probability.</p>}
      </section>

      <div className="two-col">
        <section className="card" aria-labelledby="findings">
          <h3 id="findings">Findings</h3>
          {(d.findings ?? []).length === 0 && <p className="muted">No supported findings.</p>}
          <ul className="plain">
            {(d.findings ?? []).map((f) => (
              <li key={f.claim_id}>{f.text} <SourceChips ids={f.source_ids ?? []} /></li>
            ))}
          </ul>
          {(d.unresolved_questions ?? []).length > 0 && (<>
            <h4>Unresolved</h4>
            <ul>{d.unresolved_questions!.map((q) => <li key={q}>{q}</li>)}</ul></>)}
        </section>
        <section className="card" aria-labelledby="challenges">
          <h3 id="challenges">Skeptic challenges</h3>
          {run.objections.length === 0 && <p className="muted">{run.skeptic_plan ? `Skeptic: ${run.skeptic_plan.replace(/^(run|skip):/, "")}.` : "The skeptic did not run for this case."}</p>}
          {run.objections.map((o) => (
            <div key={o.objection_id} className="objection">
              <div className="small muted">Challenged claim: {claimText(run, events, o.claim_id) || o.claim_id}</div>
              <div><strong>{o.resolved ? "Resolved" : "Unresolved"}:</strong> “{o.text}”</div>
              {o.resolution && <div className="small">{o.resolution}</div>}
            </div>
          ))}
        </section>
      </div>

      <section className="card" aria-labelledby="actions">
        <h3 id="actions">Proposed actions</h3>
        {actions.length === 0 && <p className="muted">No monetary or messaging action is proposed.</p>}
        <ol>
          {actions.map((a, i) => (
            <li key={a.action_id || i}>
              {ACTION_LABEL[a.type] ?? a.type}
              {a.type === "issue_credit" && <>, {formatMoney((a.payload as any).amount_cents, (a.payload as any).currency)} to order {(a.payload as any).order_id}</>}
              {a.type === "issue_refund" && <>, {formatMoney((a.payload as any).amount_cents, (a.payload as any).currency)} to {(a.payload as any).payment_id}</>}
              {a.approval_required && <span className="badge badge-warn">approval required</span>}
              <div className="small muted">{a.basis}</div>
            </li>
          ))}
        </ol>
        <p className="small muted">Proposed actions are never shown as completed until a write receipt exists.</p>
        {run.status === "awaiting_approval" && <Link className="btn btn-primary" href={`/cases/${run.case_id}/approval`}>Review actions</Link>}{" "}
        {!REPLAY_ONLY && <Link className="btn" href={`/cases/${run.case_id}/investigation`}>See full trace</Link>}
      </section>

      {(d.customer_draft || d.draft_unverified) && (
        <section className="card" aria-labelledby="draft">
          <h3 id="draft">Customer draft {d.verified ? "(proposed, nothing has been sent)" : "(UNVERIFIED, cannot be sent)"}</h3>
          <blockquote className="draft">{d.customer_draft || d.draft_unverified}</blockquote>
        </section>
      )}
      <p className="small muted">Run {run.run_id}, {statusLabel(run.status)}: {run.budget.model_calls} model calls, {run.budget.tool_calls} tool calls</p>
    </div>
  );
}
