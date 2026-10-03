"use client";

import { useState } from "react";
import { EvidencePanel } from "@/components/Evidence";
import { FloorWorkspace } from "@/components/Floor";
import { useCase } from "@/lib/CaseContext";

export default function FloorPage() {
  const { run, events } = useCase();
  const active = !!run && (run.status === "investigating" || run.status === "awaiting_approval");
  const [mode, setMode] = useState<"live" | "replay">("live");
  if (!run) return <p className="muted">No run yet. Press “Run investigation”, then watch the agents work here.</p>;
  return (
    <div>
      <div className="seg" role="group" aria-label="Floor mode">
        <button type="button" className={`btn${mode === "live" ? " btn-primary" : ""}`} aria-pressed={mode === "live"} onClick={() => setMode("live")}>
          Live{active ? " (running)" : ""}
        </button>
        <button type="button" className={`btn${mode === "replay" ? " btn-primary" : ""}`} aria-pressed={mode === "replay"} onClick={() => setMode("replay")}>
          Replay this run
        </button>
      </div>
      <FloorWorkspace key={mode + run.run_id} events={events} run={run} mode={mode} label={`run ${run.run_id}`} />
      <h2 className="gap" id="floor-evidence">Source records</h2>
      <p className="small muted">Receipt and policy chips in the station panel link here.</p>
      <EvidencePanel run={run} />
    </div>
  );
}
