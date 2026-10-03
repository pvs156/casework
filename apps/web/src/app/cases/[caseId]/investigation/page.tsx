"use client";

import { EvidencePanel } from "@/components/Evidence";
import { Timeline } from "@/components/Timeline";
import { statusLabel } from "@/components/StatusBadge";
import { useCase } from "@/lib/CaseContext";

export default function Investigation() {
  const { run, events } = useCase();
  if (!run) return <p className="muted">No investigation has run yet. Press “Run investigation”.</p>;
  const d = run.decision;
  return (
    <div className="invest-grid">
      <section className="card summary" aria-labelledby="sum-h">
        <h2 id="sum-h">Where this stands</h2>
        <p>{d?.summary || (run.status === "investigating" ? "The agents are gathering and checking records…" : statusLabel(run.status))}</p>
        {run.plan.length > 0 && (
          <details>
            <summary>Investigation plan ({run.plan.length} steps)</summary>
            <ol className="plain small">{run.plan.map((p) => <li key={p.step}><strong>{p.step}</strong>: {p.why}</li>)}</ol>
          </details>
        )}
        {run.skeptic_plan && <p className="small muted">Skeptic: {run.skeptic_plan.replace(/^(run|skip):/, (m) => (m === "run:" ? "ran because " : "skipped because "))}</p>}
        {run.objections.map((o) => (
          <p key={o.objection_id} className="small">{o.resolved ? "✓" : "!"} Challenge: {o.text} {o.resolution && <em>{o.resolution}</em>}</p>
        ))}
        {(d?.unresolved_questions ?? []).length > 0 && (
          <><h4>Unresolved questions</h4><ul>{d!.unresolved_questions!.map((q) => <li key={q}>{q}</li>)}</ul></>
        )}
      </section>
      <section className="evidence-col" aria-labelledby="ev-h">
        <h2 id="ev-h">Evidence</h2>
        <EvidencePanel run={run} />
      </section>
      <section className="timeline-col" aria-labelledby="tl-h">
        <h2 id="tl-h">Agent timeline</h2>
        <Timeline events={events} />
      </section>
    </div>
  );
}
