"use client";

import type { EventEnvelope, Run } from "@/lib/api";
import { ACTION_LABEL, NODE_LABEL } from "@/lib/format";

export interface Entry {
  key: string; node: string; icon: string; tone: "ok" | "warn" | "bad" | "info" | "muted"; title: string;
  detail?: string; chips?: string[]; meta?: string[]; raw: unknown;
}

const RETRYABLE = new Set(["timeout", "unavailable", "rate_limited"]);

/** Turn raw run events into readable timeline entries. Tool requests and returns are paired into one line. */
export function buildEntries(events: EventEnvelope[]): Entry[] {
  const out: Entry[] = [];
  const asked = new Map<string, EventEnvelope>();
  for (const e of events) {
    const p = e.payload;
    const k = `${e.sequence}`;
    switch (e.type) {
      case "tool_requested":
        asked.set(`${e.node}|${p.tool}`, e);
        break;
      case "tool_returned": {
        const req = asked.get(`${e.node}|${p.tool}`);
        const why = req?.payload.why as string | undefined;
        const who = NODE_LABEL[e.node] ?? e.node;
        if (p.error) {
          const retry = RETRYABLE.has(p.error) && p.attempt < 2;
          out.push({
            key: k, node: e.node, icon: retry ? "↻" : "✕", tone: retry ? "warn" : "bad",
            title: `${p.tool} failed: ${p.error}${retry ? ", retrying" : ""}`,
            detail: `${who} · attempt ${p.attempt + 1} · ${p.duration_ms} ms`, raw: { request: req?.payload, returned: p },
          });
        } else {
          out.push({
            key: k, node: e.node, icon: "✓", tone: "ok", title: `${p.tool}`, detail: why,
            chips: [p.receipt_id], meta: [`${p.duration_ms} ms`], raw: { request: req?.payload, returned: p },
          });
        }
        break;
      }
      case "claim_added":
        out.push({ key: k, node: e.node, icon: "•", tone: "info", title: p.text, chips: p.source_ids, raw: p });
        break;
      case "objection_added":
        out.push(p.resolved
          ? { key: k, node: e.node, icon: "✓", tone: "ok", title: `Challenge resolved: ${p.text}`, detail: p.resolution, raw: p }
          : { key: k, node: e.node, icon: "!", tone: "warn", title: `Challenge: ${p.text}`, raw: p });
        break;
      case "verification_failed":
        out.push({
          key: k, node: e.node, icon: "✕", tone: "bad", title: "Verification failed",
          detail: (p.failures ?? []).map((f: any) => `rule ${f.rule}: ${f.code}`).join(", "), raw: p,
        });
        break;
      case "decision_verified":
        out.push({
          key: k, node: e.node, icon: "✓", tone: "ok", title: `Verified: route ${p.route}`,
          detail: `Evidence: ${p.confidence_signal}${p.actions?.length ? ` · proposes ${p.actions.map((a: string) => ACTION_LABEL[a] ?? a).join(", ")}` : ""}`, raw: p,
        });
        break;
      case "approval_requested":
        out.push({
          key: k, node: e.node, icon: "⏸", tone: "warn", title: `Waiting for approval: ${ACTION_LABEL[p.action.type] ?? p.action.type}`,
          detail: `Action ${p.position} of ${p.total}`, raw: p,
        });
        break;
      case "approval_recorded":
        out.push({
          key: k, node: e.node, icon: p.decision === "approve" ? "✓" : p.decision === "reject" ? "✕" : "•",
          tone: p.decision === "approve" ? "ok" : "muted", title: `Lead decision: ${p.decision}`, detail: p.comment || undefined, raw: p,
        });
        break;
      case "action_executed":
        out.push(p.ok
          ? { key: k, node: e.node, icon: "✓", tone: "ok", title: `Executed (simulated): ${ACTION_LABEL[p.type] ?? p.type}`, chips: [p.receipt_id], raw: p }
          : { key: k, node: e.node, icon: "✕", tone: "bad", title: `Not executed: ${ACTION_LABEL[p.type] ?? p.type}`, detail: p.message ?? p.error, raw: p });
        break;
      case "run_completed":
        out.push({ key: k, node: e.node, icon: "■", tone: "info", title: `Run ${String(p.status).replace(/_/g, " ")}`, detail: p.terminal_reason ?? undefined, raw: p });
        break;
      case "run_failed":
        out.push({ key: k, node: e.node, icon: "✕", tone: "bad", title: "Run failed safely", detail: `Reference ${p.error_id}. No action was taken.`, raw: p });
        break;
      default:
        break;
    }
  }
  return out;
}

export function Timeline({ events }: { events: EventEnvelope[] }) {
  const entries = buildEntries(events);
  if (!entries.length) return <p className="muted">No activity yet. Start an investigation to see the agents work.</p>;
  const groups = new Map<string, Entry[]>();
  for (const en of entries) groups.set(en.node, [...(groups.get(en.node) ?? []), en]);
  return (
    <div className="timeline" aria-label="Agent timeline">
      {[...groups].map(([node, list]) => (
        <section key={node} className="tl-group">
          <h3>{NODE_LABEL[node] ?? node}</h3>
          <ol>
            {list.map((en) => (
              <li key={en.key} className={`tl tl-${en.tone}`}>
                <span className="tl-icon" aria-hidden="true">{en.icon}</span>
                <div>
                  <div className="tl-title">{en.title}</div>
                  {en.detail && <div className="tl-detail">{en.detail}</div>}
                  {(en.chips || en.meta) && <div className="chips">
                    {en.chips?.map((c) => <a key={c} className="chip" href={`#${c}`}>{c}</a>)}
                    {en.meta?.map((m) => <span key={m} className="chip chip-plain">{m}</span>)}</div>}
                  <details className="raw"><summary>raw</summary><pre>{JSON.stringify(en.raw, null, 2)}</pre></details>
                </div>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}

const RAIL = [
  { label: "Triage", nodes: ["triage"] }, { label: "Records", nodes: ["investigate", "single_agent"] },
  { label: "Policy", nodes: ["policy_research", "single_agent"] }, { label: "Challenge", nodes: ["skeptic"] },
  { label: "Decision", nodes: ["resolve", "single_agent"] }, { label: "Verification", nodes: ["verify"] },
];

export function ProgressRail({ events, run }: { events: EventEnvelope[]; run: Run | null }) {
  const done = new Set(events.filter((e) => e.type === "node_completed").map((e) => e.node));
  const started = new Set(events.filter((e) => e.type === "node_started").map((e) => e.node));
  const finished = run && ["completed", "escalated", "needs_clarification", "failed"].includes(run.status);
  return (
    <ol className="rail" aria-label="Investigation progress">
      {RAIL.map((r) => {
        let state = "pending";
        if (r.nodes.some((n) => done.has(n))) state = "done";
        else if (r.nodes.some((n) => started.has(n))) state = "active";
        else if (r.label === "Challenge" && run?.skeptic_plan?.startsWith("skip")) state = "skipped";
        else if (finished) state = "notreached";
        const icon = { done: "✓", active: "●", skipped: "–", notreached: "–", pending: "○" }[state];
        const word = { done: "done", active: "in progress", skipped: "skipped", notreached: "not reached", pending: "waiting" }[state];
        return (
          <li key={r.label} className={`rail-step rail-${state}`}>
            <span aria-hidden="true">{icon}</span> {r.label} <span className="sr-only">{word}</span>
            {state === "skipped" && <small> ({run?.skeptic_plan?.replace("skip:", "")})</small>}
          </li>
        );
      })}
    </ol>
  );
}
