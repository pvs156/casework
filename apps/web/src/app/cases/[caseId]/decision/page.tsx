"use client";

import { DecisionView } from "@/components/DecisionView";
import { EvidencePanel } from "@/components/Evidence";
import { useCase } from "@/lib/CaseContext";

export default function DecisionPage() {
  const { run, events } = useCase();
  if (!run) return <p className="muted">No decision yet. Run an investigation first.</p>;
  return (
    <div className="decision-grid">
      <DecisionView run={run} events={events} />
      <aside aria-labelledby="src-h">
        <h2 id="src-h">Source records</h2>
        <EvidencePanel run={run} />
      </aside>
    </div>
  );
}
