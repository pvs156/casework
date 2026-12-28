"use client";

import { useEffect, useRef } from "react";
import type { CaseFormModel, FormAction } from "@/lib/caseForm";
import type { StationId } from "@/lib/floor";

/** Which part of the form to show for a walkthrough step. The skeptic circles a payment, so that step starts there. */
const PART: Partial<Record<StationId, string>> = { investigator: "payments", policy: "policy", skeptic: "payments", verifier: "actions", lead: "actions", execute: "actions" };

const ACTION_NAME: Record<string, string> = { issue_credit: "Store credit", send_customer_message: "Message to Maya" };
const STATE_TEXT = { checked: "Passed the code check", waiting: "Waiting for a person", approve: "Approved", reject: "Rejected", revise: "Sent back" } as const;

function Blank({ children = "Not checked yet" }: { children?: string }) {
  return <p className="cf-blank">{children}</p>;
}

function PenCircle() {
  return (
    <svg className="cf-pen" viewBox="0 0 200 80" preserveAspectRatio="none" aria-hidden="true">
      <path pathLength="1" d="M150 10C104 1 38 6 17 27C-4 49 32 73 96 74C158 75 198 58 192 35C186 13 128 3 74 13" />
    </svg>
  );
}

function ActionPart({ a }: { a: FormAction }) {
  const ruled = a.state === "approve" || a.state === "reject" || a.state === "revise";
  return (
    <section className="cf-part cf-action">
      <h3>{ACTION_NAME[a.type] ?? a.type}</h3>
      {a.state === "blank" ? <Blank>Nothing proposed yet</Blank> : (
        <>
          {a.amount && <p className="cf-money">{a.amount}</p>}
          {a.text && <p className="cf-message">{a.text}</p>}
          {ruled
            ? <p className={`cf-stamp cf-stamp-${a.state}`}>{STATE_TEXT[a.state as keyof typeof STATE_TEXT]}</p>
            : <p className="cf-status">{STATE_TEXT[a.state as keyof typeof STATE_TEXT]}</p>}
          {ruled && <p className="cf-note">{a.executed ? "Recorded once. Simulated, no real money." : a.state === "reject" ? "No action was taken." : a.comment}</p>}
        </>
      )}
    </section>
  );
}

export function CaseForm({ form, station = null }: { form: CaseFormModel; station?: StationId | null }) {
  const ref = useRef<HTMLElement>(null);
  const part = station ? PART[station] : undefined;
  // On a phone the form is taller than the space above the step text, so bring the part being discussed into view.
  useEffect(() => {
    if (!part || !window.matchMedia?.("(max-width: 900px)").matches) return;
    const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    ref.current?.querySelector(`[data-part="${part}"]`)?.scrollIntoView?.({ block: "start", behavior: calm ? "auto" : "smooth" });
  }, [part]);

  const { challenge } = form;
  const challenged = form.payments.find((p) => p.id === challenge?.paymentId);
  /** The recorded wording, with the payment named by its amount and date instead of its internal id. */
  const readable = (t: string) => (challenged ? t.replace(challenged.id, `the ${challenged.amount} payment from ${challenged.date}`) : t);
  return (
    <section className="cf" aria-label="Maya's case form" ref={ref}>
      <section className="cf-part cf-payments" data-part="payments">
        <header><h3>Payments on Maya’s order</h3><p>{form.items}</p></header>
        <ul>
          {form.payments.map((p) => (
            <li key={p.id}>
              <span className="cf-date">{p.date}</span>
              <span className="cf-amount">{p.amount}{challenge?.paymentId === p.id && <PenCircle />}</span>
              {p.finding
                ? <strong className="cf-finding">{p.finding === "hold" ? "A hold, not a charge" : "Charged"}</strong>
                : <span className="cf-blank">Not checked yet</span>}
            </li>
          ))}
        </ul>
        <p className="cf-delivery">
          <span>Promised {form.promised}, arrived {form.delivered}</span>
          {form.daysLate !== null && <strong>{form.daysLate} days late</strong>}
        </p>
      </section>

      <section className="cf-part cf-policy" data-part="policy">
        <h3>Late delivery policy</h3>
        {!form.policyChecked ? <Blank /> : (
          <ul>
            {form.policies.map((p) => (
              <li key={p.version} className={p.applies ? "applies" : "retired"}>
                <strong>Version {p.version}: {p.threshold} days late earns {p.credit}</strong>
                <span>{p.applies ? `Applies. Maya ordered on ${form.placed}.` : `Starts ${p.from}, so it can’t be used.`}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="cf-part cf-challenge">
        <h3>Skeptic’s challenge</h3>
        {!challenge ? <Blank>No challenge yet</Blank> : (
          <>
            <p className="cf-question">{readable(challenge.text)}</p>
            <p>{challenge.resolved ? readable(challenge.resolution) : "Reading the payment records again."}</p>
          </>
        )}
      </section>

      <div className="cf-actions" data-part="actions">
        {form.actions.map((a) => <ActionPart key={a.type} a={a} />)}
      </div>
    </section>
  );
}
