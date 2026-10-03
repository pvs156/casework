"use client";

import { useRef, useState } from "react";
import type { ProposedAction } from "@/generated/types";
import type { Role } from "@/lib/api";
import { ACTION_LABEL, formatMoney } from "@/lib/format";

export type Decide = (decision: "approve" | "reject" | "revise", comment: string, payload?: Record<string, unknown>) => Promise<void>;

interface Props {
  action: ProposedAction;
  position: number;
  total: number;
  role: Role;
  verified: boolean;
  onDecide: Decide;
}

function effect(a: ProposedAction): string {
  const p = a.payload as Record<string, any>;
  if (a.type === "issue_credit") return `A simulated ${formatMoney(p.amount_cents, p.currency)} store credit is recorded for order ${p.order_id}. Nothing is sent to the customer.`;
  if (a.type === "issue_refund") return `A simulated ${formatMoney(p.amount_cents, p.currency)} refund is recorded against payment ${p.payment_id}.`;
  if (a.type === "send_customer_message") return "The exact text below is recorded as sent (simulated). No real email is delivered.";
  return "A bounded note is added to the ticket.";
}

export function ActionReview({ action, position, total, role, verified, onDecide }: Props) {
  const lock = useRef(false);
  const [submittedFor, setSubmittedFor] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [editing, setEditing] = useState(false);
  const p = action.payload as Record<string, any>;
  const [draft, setDraft] = useState<string>(typeof p.text === "string" ? p.text : "");
  const done = submittedFor === action.action_id;
  const isLead = role === "support_lead";

  async function go(decision: "approve" | "reject" | "revise", payload?: Record<string, unknown>) {
    if (lock.current || done) return; // repeated clicks and refreshes must never duplicate an action
    lock.current = true;
    setSubmittedFor(action.action_id);
    try {
      await onDecide(decision, comment, payload);
    } catch {
      setSubmittedFor(null); // the parent shows the error; allow a retry only because the request itself failed
    } finally {
      lock.current = false;
    }
  }

  return (
    <section className="card review" aria-labelledby="review-title">
      <h2 id="review-title">
        Review action {position} of {total}: {ACTION_LABEL[action.type] ?? action.type}
      </h2>
      <dl>
        {action.type === "issue_credit" && (<>
          <dt>Order</dt><dd>{p.order_id}</dd><dt>Amount</dt><dd><strong>{formatMoney(p.amount_cents, p.currency)}</strong></dd></>)}
        {action.type === "issue_refund" && (<>
          <dt>Payment</dt><dd>{p.payment_id}</dd><dt>Amount</dt><dd><strong>{formatMoney(p.amount_cents, p.currency)}</strong></dd></>)}
        {action.type === "send_customer_message" && (<><dt>Customer</dt><dd>{p.customer_id}</dd></>)}
        <dt>Basis</dt><dd>{action.basis || "Supported by verified findings."}</dd>
        {action.expected_record_version != null && (<><dt>Order version</dt><dd>{action.expected_record_version}</dd></>)}
        <dt>Action ID</dt><dd><code>{action.action_id}</code></dd>
        <dt>Payload hash</dt><dd><code className="small">{action.payload_hash.slice(0, 23)}…</code></dd>
      </dl>
      {action.type === "send_customer_message" && (
        editing ? (
          <label className="field">Edit message (creates a new action that needs its own approval)
            <textarea value={draft} onChange={(e) => setDraft(e.target.value)} rows={7} />
          </label>
        ) : (
          <blockquote className="draft" aria-label="Exact message text">{p.text}</blockquote>
        )
      )}
      <p><strong>Expected effect if approved:</strong> {effect(action)}</p>

      {!verified ? (
        <p className="banner banner-bad" role="alert">Needs review: this proposal did not pass verification, so it cannot be approved.</p>
      ) : !isLead ? (
        <p className="banner banner-warn">Only a support lead can approve or reject this action. Switch the demo role to “support lead”.</p>
      ) : done ? (
        <p className="banner banner-info" role="status">Decision sent. Waiting for the run to record it…</p>
      ) : (
        <>
          <label className="field">Comment (optional)
            <input value={comment} onChange={(e) => setComment(e.target.value)} maxLength={500} />
          </label>
          <div className="row">
            <button type="button" className="btn btn-danger" onClick={() => go("reject")}>Reject</button>
            {action.type === "send_customer_message" && (editing ? (
              <button type="button" className="btn" onClick={() => go("revise", { text: draft })}>Submit edited version</button>
            ) : (
              <button type="button" className="btn" onClick={() => setEditing(true)}>Edit message</button>
            ))}
            <button type="button" className="btn btn-primary" onClick={() => go("approve")}>Approve this exact action</button>
          </div>
        </>
      )}
    </section>
  );
}
