import type { EventEnvelope, Run } from "./api";

/**
 * Everything the "Casework floor" shows is derived from the real run events. Nothing here invents progress:
 * a station is active only if a recorded node_started has no matching node_completed yet, parallel work is reported
 * only when recorded event intervals overlap, and every tool call/claim/objection listed is an actual event.
 */
export type StationId =
  | "triage" | "investigator" | "policy" | "skeptic" | "resolution" | "single" | "verifier" | "lead" | "execute";
export type StationState = "idle" | "active" | "done" | "skipped" | "blocked" | "waiting";

export interface StationMeta { id: StationId; label: string; role: string; kind: "agent" | "gate" | "human" | "system"; nodes: string[] }

export const STATIONS: StationMeta[] = [
  { id: "triage", label: "Triage", role: "Splits the request into issues and plans bounded investigation steps. Read-only; no tools.", kind: "agent", nodes: ["triage"] },
  { id: "investigator", label: "Investigator", role: "Reads orders, payments, shipments and ticket history for this customer only.", kind: "agent", nodes: ["investigate"] },
  { id: "policy", label: "Policy researcher", role: "Retrieves policy passages and checks which version applies on the governing date.", kind: "agent", nodes: ["policy_research"] },
  { id: "skeptic", label: "Skeptic", role: "Challenges the weakest claim and may request one targeted re-read.", kind: "agent", nodes: ["skeptic"] },
  { id: "resolution", label: "Decision desk", role: "Reconciles the findings and drafts a typed decision. Cannot write.", kind: "agent", nodes: ["reconcile", "resolve"] },
  { id: "single", label: "Single agent", role: "Baseline variant: one agent reads everything and decides in one call.", kind: "agent", nodes: ["single_agent"] },
  { id: "verifier", label: "Verifier gate", role: "Deterministic code checks ids, amounts, policy dates, citations and approvals. No model judgement.", kind: "gate", nodes: ["verify"] },
  { id: "lead", label: "Support lead", role: "A human approves or rejects each sensitive action, bound to its exact payload.", kind: "human", nodes: ["prepare_approval", "approval"] },
  { id: "execute", label: "Execute (simulated)", role: "Runs only approved actions, with an idempotency key and a receipt.", kind: "system", nodes: ["execute"] },
];

export interface ToolCall {
  seq: number; tool: string; caller: string; why?: string; ms?: number; receiptId?: string | null; error?: string | null;
  attempt: number; args?: Record<string, unknown>;
}
export interface ClaimView { seq: number; id: string; text: string; sources: string[] }
export interface ObjectionView { seq: number; id: string; text: string; claimId: string; resolved: boolean; resolution: string }
export interface Usage { model_calls?: number; tool_calls?: number; input_tokens?: number; output_tokens?: number; elapsed_s?: number; cost_usd?: number }
export interface StationView {
  meta: StationMeta; state: StationState; startSeq: number | null; endSeq: number | null; durationMs: number | null;
  toolCalls: ToolCall[]; claims: ClaimView[]; objections: ObjectionView[]; notes: string[]; usage: Usage | null;
  events: EventEnvelope[];
}
export interface Flight { id: number; from: "records" | "policy"; to: "resolution"; label: string; sources: string[] }
export interface FloorModel {
  stations: Record<StationId, StationView>;
  flights: Flight[];
  activeFlight: Flight | null;
  parallel: [StationId, StationId][];
  archives: { records: { active: boolean; reads: number }; policy: { active: boolean; reads: number } };
  finished: boolean;
  finalStatus: string | null;
  narration: string;
  lastSeq: number;
}

const trim = (s: string, n = 90) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const nodeToStation = new Map<string, StationId>(STATIONS.flatMap((s) => s.nodes.map((n) => [n, s.id] as [string, StationId])));

export function visibleStations(run?: Pick<Run, "variant"> | null): StationMeta[] {
  const single = run?.variant === "single";
  return STATIONS.filter((s) => (single ? !["triage", "investigator", "policy", "skeptic", "resolution"].includes(s.id) : s.id !== "single"));
}

export function deriveFloor(events: EventEnvelope[], run?: Pick<Run, "skeptic_plan" | "variant"> | null): FloorModel {
  const stations = Object.fromEntries(STATIONS.map((m) => [m.id, {
    meta: m, state: "idle", startSeq: null, endSeq: null, durationMs: null, toolCalls: [], claims: [], objections: [],
    notes: [], usage: null, events: [],
  } as StationView])) as Record<StationId, StationView>;

  const started: Record<StationId, number> = Object.fromEntries(STATIONS.map((s) => [s.id, 0])) as Record<StationId, number>;
  const completed: Record<StationId, number> = { ...started };
  const asked = new Map<string, EventEnvelope>();
  const flights: Flight[] = [];
  const archives = { records: { active: false, reads: 0 }, policy: { active: false, reads: 0 } };
  let leadRequested = 0, leadRecorded = 0;
  let verifierLast: "failed" | "verified" | null = null;
  let finished = false, finalStatus: string | null = null, narration = "";
  const lastSeq = events.length ? events[events.length - 1].sequence : 0;
  // one interval per node run (a station can own several nodes or run one twice); overlap is judged per interval
  const runs: Record<string, { start: number; end: number | null }[]> = {};

  for (const e of events) {
    const sid = nodeToStation.get(e.node);
    const st = sid ? stations[sid] : undefined;
    if (st) st.events.push(e);
    const p = e.payload ?? {};
    switch (e.type) {
      case "node_started":
        if (sid) {
          started[sid] += 1;
          if (st!.startSeq === null) st!.startSeq = e.sequence;
          (runs[e.node] ??= []).push({ start: e.sequence, end: null });
          if (e.node !== "prepare_approval") narration = `${st!.meta.label} is working.`;
        }
        break;
      case "node_completed":
        if (sid) {
          completed[sid] += 1;
          st!.endSeq = e.sequence;
          const openRun = [...(runs[e.node] ?? [])].reverse().find((r) => r.end === null);
          if (openRun) openRun.end = e.sequence;
          if (typeof p.duration_ms === "number") st!.durationMs = (st!.durationMs ?? 0) + p.duration_ms;
          if (p.usage) {
            const u = p.usage as Usage;
            const prev = st!.usage ?? {};
            st!.usage = { ...prev, ...u };
          }
          if (p.terminal_reason) st!.notes.push(`Stopped: ${String(p.terminal_reason).replace(/_/g, " ")}`);
        }
        break;
      case "tool_requested":
        asked.set(`${e.node}|${p.tool}`, e);
        if (sid === "investigator" || sid === "single" || sid === "skeptic" || sid === "execute") archives.records.active = true;
        if (sid === "policy" || sid === "single") archives.policy.active = true;
        narration = `${st?.meta.label ?? e.node} is calling ${p.tool}${p.why ? `: ${p.why}` : ""}`;
        break;
      case "tool_returned": {
        const req = asked.get(`${e.node}|${p.tool}`);
        if (st) {
          st.toolCalls.push({ seq: e.sequence, tool: p.tool, caller: p.caller, why: req?.payload.why, ms: p.duration_ms,
            receiptId: p.receipt_id, error: p.error, attempt: p.attempt ?? 0, args: req?.payload.args });
        }
        if (p.tool === "search_policy") { archives.policy.reads += 1; archives.policy.active = false; }
        else { archives.records.reads += 1; archives.records.active = false; }
        break;
      }
      case "claim_added":
        if (st) st.claims.push({ seq: e.sequence, id: p.claim_id, text: p.text, sources: p.source_ids ?? [] });
        if (sid === "investigator" || sid === "single") flights.push({ id: e.sequence, from: "records", to: "resolution", label: trim(p.text), sources: p.source_ids ?? [] });
        if (sid === "policy") flights.push({ id: e.sequence, from: "policy", to: "resolution", label: trim(p.text), sources: p.source_ids ?? [] });
        narration = `${st?.meta.label ?? e.node} found: ${trim(p.text, 120)}`;
        break;
      case "objection_added": {
        const sk = stations.skeptic;
        const ob: ObjectionView = { seq: e.sequence, id: p.objection_id, text: p.text, claimId: p.claim_id, resolved: !!p.resolved, resolution: p.resolution ?? "" };
        const i = sk.objections.findIndex((o) => o.id === ob.id);
        if (i >= 0) sk.objections[i] = ob; else sk.objections.push(ob);
        sk.events.push(e);
        narration = ob.resolved ? `Skeptic's challenge resolved: ${trim(ob.resolution || ob.text, 110)}` : `Skeptic challenges: ${trim(ob.text, 110)}`;
        break;
      }
      case "verification_failed":
        verifierLast = "failed";
        stations.verifier.notes.push(`Rejected: ${(p.failures ?? []).map((f: any) => `rule ${f.rule} ${f.code}`).join(", ")}`);
        narration = "The verifier blocked the decision.";
        break;
      case "decision_verified":
        verifierLast = "verified";
        stations.verifier.notes.push(`Passed. Route ${p.route}, evidence ${p.confidence_signal}.`);
        narration = "The verifier passed the decision.";
        break;
      case "approval_requested":
        leadRequested += 1;
        stations.lead.events.push(e);
        narration = `Waiting for the support lead to review action ${p.position} of ${p.total}.`;
        break;
      case "approval_recorded":
        leadRecorded += 1;
        stations.lead.events.push(e);
        stations.lead.notes.push(`Lead ${p.decision}${p.comment ? `: ${p.comment}` : ""}`);
        narration = `The support lead decided: ${p.decision}.`;
        break;
      case "action_executed":
        stations.execute.events.push(e);
        stations.execute.notes.push(p.ok ? `Executed ${String(p.type).replace(/_/g, " ")} (simulated), receipt ${p.receipt_id}` : `Not executed: ${p.message ?? p.error}`);
        narration = p.ok ? "An approved action was executed (simulated)." : "An action was not executed.";
        break;
      case "run_completed":
        finished = true; finalStatus = p.status; narration = `Run ${String(p.status).replace(/_/g, " ")}.`;
        break;
      case "run_failed":
        finished = true; finalStatus = "failed"; narration = "The run failed safely; no action was taken.";
        break;
      default:
        break;
    }
  }

  for (const m of STATIONS) {
    const s = stations[m.id];
    if (m.id === "lead") {
      s.state = leadRequested === 0 ? "idle" : leadRecorded < leadRequested ? "waiting" : "done";
      continue;
    }
    if (started[m.id] === 0) { s.state = "idle"; continue; }
    s.state = completed[m.id] >= started[m.id] ? "done" : "active";
  }
  if (stations.verifier.state === "done" && verifierLast === "failed") stations.verifier.state = "blocked";
  if (stations.skeptic.state === "idle" && run?.skeptic_plan?.startsWith("skip")) {
    stations.skeptic.state = "skipped";
    stations.skeptic.notes.push(`Skipped: ${run.skeptic_plan.replace("skip:", "")}`);
  }
  if (finished && stations.execute.state === "idle" && stations.execute.events.length === 0) stations.execute.state = "idle";

  // Parallel only when the recorded intervals overlap (by event order), never because the diagram is drawn side by side.
  const parallel: [StationId, StationId][] = [];
  const ids = STATIONS.filter((m) => m.id !== "lead").map((m) => m.id);
  const intervals = (id: StationId): [number, number][] =>
    stations[id].meta.nodes.flatMap((n) => (runs[n] ?? []).map((r) => [r.start, r.end ?? lastSeq + 1] as [number, number]));
  for (let i = 0; i < ids.length; i++) {
    for (let j = i + 1; j < ids.length; j++) {
      const A = intervals(ids[i]), B = intervals(ids[j]);
      if (A.some((a) => B.some((b) => a[0] < b[1] && b[0] < a[1]))) parallel.push([ids[i], ids[j]]);
    }
  }

  return {
    stations, flights, activeFlight: flights.length ? flights[flights.length - 1] : null, parallel, archives, finished,
    finalStatus, narration, lastSeq,
  };
}

/** Stations that ran at the same time as `id`, per the recorded events. Empty means: do not claim parallelism. */
export function parallelWith(model: FloorModel, id: StationId): StationId[] {
  return model.parallel.flatMap(([a, b]) => (a === id ? [b] : b === id ? [a] : []));
}

export const STATE_LABEL: Record<StationState, string> = {
  idle: "not reached yet", active: "working now", done: "done", skipped: "skipped", blocked: "blocked by the verifier",
  waiting: "waiting for a human",
};
