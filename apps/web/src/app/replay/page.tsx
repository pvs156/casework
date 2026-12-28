"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { DecisionView } from "@/components/DecisionView";
import { EvidencePanel } from "@/components/Evidence";
import { FloorWorkspace } from "@/components/Floor";
import { REPLAY_ONLY, type EventEnvelope, type Run } from "@/lib/api";
import { buildTour } from "@/lib/tour";

interface Recording { meta: { title: string; recorded_at: string; provider: string; data: string; note: string }; run: Run; events: EventEnvelope[] }

/** Public, backend-free replay of one real recorded run. Visitors can explore it without keys or a running API. */
export default function ReplayPage() {
  const [rec, setRec] = useState<Recording | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    fetch("/replays/maya-run.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then(setRec).catch(() => setErr("The recorded run could not be loaded."));
  }, []);
  if (err) return <p className="banner banner-bad" role="alert">{err}</p>;
  if (!rec) return <p className="muted">Loading the recorded run…</p>;
  return (
    <div>
      <h1>The Casework floor</h1>
      <p className="banner banner-info" role="note">
        <strong>Recorded replay, not a live system.</strong> {rec.meta.note} Provider: {rec.meta.provider}. Data: {rec.meta.data}. Recorded {rec.meta.recorded_at.slice(0, 10)}.
        {" "}Click any station to see its real tool calls, receipts and objections.
      </p>
      <FloorWorkspace events={rec.events} run={rec.run} mode="replay" label={rec.meta.title} tour={buildTour(rec.events)} />
      <h2 className="gap">What it decided</h2>
      <div className="decision-grid">
        <DecisionView run={rec.run} events={rec.events} />
        <aside aria-labelledby="src-h"><h2 id="src-h">Source records</h2><EvidencePanel run={rec.run} /></aside>
      </div>
      <p className="small muted">Want the live version? Run the app locally (see the README) and open any case’s <em>Floor</em> tab.
        {REPLAY_ONLY ? <a href="https://github.com/pvs156/casework">Code and README on GitHub</a> : <Link href="/">Back to the inbox</Link>}</p>
    </div>
  );
}
