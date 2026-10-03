"use client";

import { useState } from "react";
import { ActionReview, type Decide } from "@/components/ActionReview";
import { StatusBadge } from "@/components/StatusBadge";
import { api, ApiError } from "@/lib/api";
import { useCase } from "@/lib/CaseContext";
import { ACTION_LABEL, reasonText } from "@/lib/format";
import { useSession } from "@/lib/session";

export default function Approval() {
  const { run, detail, reload } = useCase();
  const { session } = useSession();
  const [err, setErr] = useState<string | null>(null);
  const [dl, setDl] = useState(false);
  if (!run || !detail) return <p className="muted">There is nothing to approve yet. Run an investigation first.</p>;

  const pending = run.pending;
  const decide: Decide = async (decision, comment, payload) => {
    setErr(null);
    try {
      await api.decide(run.case_id, run.run_id, {
        action_id: pending!.action.action_id, decision, payload_hash: pending!.action.payload_hash, comment, payload,
      });
      await reload();
    } catch (e) {
      const msg = e instanceof ApiError
        ? e.status === 410 ? "That approval expired. Ask for a renewed review; nothing was executed."
          : e.status === 403 ? "Only a support lead can approve or reject this action."
            : e.message
        : "Could not send the decision.";
      setErr(msg);
      throw e;
    }
  };

  async function download() {
    setDl(true);
    try {
      const blob = await api.trace(run!.case_id, run!.run_id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `trace_${run!.run_id}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      setErr("Could not download the trace.");
    } finally {
      setDl(false);
    }
  }

  const final = ["completed", "escalated", "failed", "needs_clarification"].includes(run.status);
  return (
    <div className="approval-grid">
      <div>
        {err && <p className="banner banner-bad" role="alert">{err}</p>}
        {pending && run.status === "awaiting_approval" && (
          <ActionReview action={pending.action} position={pending.position} total={pending.total}
            role={session?.role ?? "support_operator"} verified={!!run.decision?.verified} onDecide={decide} />
        )}
        {!pending && !final && <p className="muted">Waiting for the run to reach an approval step…</p>}
        {run.status === "investigating" && run.executed.length + run.rejected.length > 0 && (
          <p className="banner banner-info" role="status">Executing…</p>)}

        <section className="card" aria-labelledby="audit-h">
          <h2 id="audit-h">Audit trail</h2>
          {run.executed.length + run.rejected.length === 0 && <p className="muted">No action has been executed or rejected yet.</p>}
          <ul className="plain">
            {run.executed.map((e) => (
              <li key={e.action_id}>
                {e.ok
                  ? <>✓ <strong>{ACTION_LABEL[e.type] ?? e.type}</strong> executed (simulated) · receipt <a className="chip" href={`#${e.receipt_id}`}>{e.receipt_id}</a>
                    {e.result && <div className="small muted">{Object.entries(e.result).filter(([k]) => /_id$/.test(k) && k !== "action_id").map(([k, v]) => `${k}: ${v}`).join(" · ")}</div>}</>
                  : <>✕ <strong>{ACTION_LABEL[e.type] ?? e.type}</strong> was not executed: {e.message ?? e.error}</>}
              </li>
            ))}
            {run.rejected.map((r) => (
              <li key={r.action_id}>✕ <strong>{ACTION_LABEL[r.type] ?? r.type}</strong> rejected{r.comment ? `: “${r.comment}”` : ""}. No action was executed.</li>
            ))}
          </ul>
          {final && (
            <p>
              Final status: <StatusBadge status={run.status} />
              {run.terminal_reason && !run.terminal_reason.startsWith("route_") && <span className="small muted"> {reasonText(run.terminal_reason)}</span>}
            </p>
          )}
          <button className="btn" onClick={download} disabled={dl}>{dl ? "Preparing…" : "Download redacted trace (JSON)"}</button>
        </section>
      </div>
      <aside aria-labelledby="receipts-h">
        <h2 id="receipts-h">Receipts</h2>
        <ul className="plain small receipts">
          {run.receipts.map((r) => (
            <li id={r.receipt_id} key={r.receipt_id}><code>{r.receipt_id}</code> · {r.tool}
              <details className="raw"><summary>response</summary><pre>{JSON.stringify(r.response, null, 2)}</pre></details></li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
