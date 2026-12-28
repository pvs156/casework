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
  if (err) return <p className="wrap banner banner-bad" role="alert">{err}</p>;
  if (!rec) return <div className="stage stage-loading"><p className="wrap">Opening Maya’s case…</p></div>;
  return (
    <div>
      <FloorWorkspace events={rec.events} run={rec.run} mode="replay" tour={buildTour(rec.events)}
        intro={<>
          <h1>“My package was four days late and I was charged twice.”</h1>
          <p>Maya wants a refund. AI agents read her records, challenge each other’s findings and draft an answer. No money moves and no message goes out until a person approves it.</p>
        </>}
        note={
          <p className="recorded" role="note">
            <strong>Recorded replay, not a live system.</strong> {rec.meta.note} Data: {rec.meta.data}. Recorded {rec.meta.recorded_at.slice(0, 10)}.
          </p>
        } />
      <div className="wrap result">
        <DecisionView run={rec.run} events={rec.events} />
        <section aria-labelledby="src-h"><h2 id="src-h">The records behind it</h2><EvidencePanel run={rec.run} /></section>
        <p>{REPLAY_ONLY
          ? <>To run it live on your own machine, <a href="https://github.com/pvs156/casework">get the code from GitHub</a>.</>
          : <Link href="/">Back to the inbox</Link>}</p>
      </div>
    </div>
  );
}
