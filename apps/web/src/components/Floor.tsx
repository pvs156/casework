"use client";

import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import type { EventEnvelope, Run } from "@/lib/api";
import type { TourStep } from "@/lib/tour";
import { SPEEDS, useReplay } from "@/lib/useReplay";
import {
  STATE_LABEL, deriveFloor, parallelWith, visibleStations, type FloorModel, type StationId, type StationMeta, type StationState, type StationView,
} from "@/lib/floor";
import { deriveCaseRecord } from "@/lib/caseRecord";
import { CaseTable, type LampId } from "./CaseTable";
import { LazyJson } from "./LazyJson";

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const duration = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`);

/** What a lane draws, taken from the recorded events. Positions are event numbers, not clock time. */
interface Lane { bars: { from: number; to: number }[]; marks: { at: number; kind: "read" | "finding" | "challenge" | "ruling" }[] }

function laneOf(meta: StationMeta, events: EventEnvelope[]): Lane {
  const lane: Lane = { bars: [], marks: [] };
  const open = new Map<string, number>();
  const [starts, ends] = meta.id === "lead" ? ["approval_requested", "approval_recorded"] : ["node_started", "node_completed"];
  events.forEach((e, i) => {
    if (!meta.nodes.includes(e.node)) return;
    if (e.type === starts) open.set(e.node, i);
    if (e.type === ends && open.has(e.node)) { lane.bars.push({ from: open.get(e.node)!, to: i + 1 }); open.delete(e.node); }
    if (e.type === "tool_returned") lane.marks.push({ at: i, kind: "read" });
    if (e.type === "claim_added") lane.marks.push({ at: i, kind: "finding" });
    if (e.type === "objection_added") lane.marks.push({ at: i, kind: "challenge" });
    if (e.type === "decision_verified" || e.type === "verification_failed" || e.type === "approval_recorded") lane.marks.push({ at: i, kind: "ruling" });
  });
  for (const from of open.values()) lane.bars.push({ from, to: events.length });
  return lane;
}

function LaneButton({ view, lane, total, cursor, selected, onSelect, parallel }: {
  view: StationView; lane: Lane; total: number; cursor: number; selected: boolean; onSelect: () => void; parallel: boolean;
}) {
  const { meta, state } = view;
  const x = (n: number) => `${(100 * n) / Math.max(1, total)}%`;
  return (
    <button type="button" className={`lane lane-${state}${selected ? " selected" : ""}`} onClick={onSelect} aria-pressed={selected}
      aria-label={`${meta.label}: ${STATE_LABEL[state]}. ${view.toolCalls.length} tool calls. Select for details.`} data-station={meta.id} data-state={state}>
      <span className="lane-label">
        <span className="lane-name">{meta.label}</span>
        <span className="lane-state">{STATE_LABEL[state]}{view.durationMs !== null && state === "done" ? ` in ${duration(view.durationMs)}` : ""}</span>
        {parallel && <span className="lane-par">ran in parallel</span>}
      </span>
      <span className="track" aria-hidden="true">
        {lane.bars.map((b) => (
          <span key={b.from} className="bar" style={{ left: x(b.from), width: x(b.to - b.from) }}>
            <span className="bar-done" style={{ width: `${100 * Math.max(0, Math.min(1, (cursor - b.from) / (b.to - b.from)))}%` }} />
          </span>
        ))}
        {lane.marks.map((m) => <span key={m.at} className={`mark mark-${m.kind}${m.at < cursor ? " on" : ""}`} style={{ left: x(m.at + 0.5) }} />)}
      </span>
    </button>
  );
}

/** One lane per station, one column per recorded event. In a replay the lanes ahead of the playhead are drawn as outlines. */
export function Floor({ model, run, events, cursor, selected, onSelect, live }: {
  model: FloorModel; run?: Pick<Run, "variant"> | null; events: EventEnvelope[]; cursor: number;
  selected: StationId | null; onSelect: (id: StationId) => void; live: "off" | "polite";
}) {
  const stations = visibleStations(run);
  const lanes = useMemo(() => new Map(visibleStations(run).map((m) => [m.id, laneOf(m, events)])), [events, run]);
  const parallelIds = new Set(model.parallel.flat());
  return (
    <section aria-label="Casework floor: a view of the agents' work">
      <p className="narration" role="status" aria-live={live}>{model.narration || "Nothing has happened yet."}</p>
      <div className="lanes" data-testid="floor-canvas" style={{ "--at": cursor / Math.max(1, events.length) } as CSSProperties}>
        {stations.map((m) => (
          <LaneButton key={m.id} view={model.stations[m.id]} lane={lanes.get(m.id)!} total={events.length} cursor={cursor}
            selected={selected === m.id} onSelect={() => onSelect(m.id)} parallel={parallelIds.has(m.id)} />
        ))}
      </div>
      <p className="small muted">Bars show who was working. Squares are tool calls, circles are findings and diamonds are rulings. Rings mark the skeptic’s challenge and its answer.</p>
    </section>
  );
}

export function StationPanel({ model, id, run }: { model: FloorModel; id: StationId | null; run?: Pick<Run, "variant"> | null }) {
  if (!id) return <aside className="detail"><h3>Pick a row</h3><p>Each row opens to show what that agent, check or person did: the records it read, its receipts, its findings and its time.</p></aside>;
  const v = model.stations[id];
  const par = parallelWith(model, id).map((p) => model.stations[p].meta.label);
  return (
    <aside className="detail" aria-label={`${v.meta.label} details`}>
      <h3>{v.meta.label}</h3>
      <p>{v.meta.role}</p>
      <dl>
        <dt>Status</dt><dd>{STATE_LABEL[v.state]}</dd>
        <dt>Time spent</dt><dd>{v.durationMs === null ? "none recorded" : `${duration(v.durationMs)}, as recorded`}</dd>
        {v.usage && (<>
          <dt>Model calls</dt><dd>{v.usage.model_calls ?? 0}{v.usage.input_tokens ? ` (${v.usage.input_tokens} tokens in, ${v.usage.output_tokens ?? 0} out)` : ""}</dd>
          <dt>Tool calls</dt><dd>{v.usage.tool_calls ?? 0}</dd></>)}
        {par.length > 0 && (<><dt>Parallel</dt><dd>Ran at the same time as {par.join(", ")} (the recorded events overlap).</dd></>)}
      </dl>
      {v.toolCalls.length > 0 && (<>
        <h4>Tool calls</h4>
        <ul className="plain" data-testid="station-toolcalls">
          {v.toolCalls.map((t) => (
            <li key={t.seq}>
              <strong>{t.tool}</strong>{t.error ? ` failed: ${t.error}` : ""}{t.ms !== undefined ? <span className="muted">, {t.ms} ms</span> : ""}
              {t.why && <div className="small muted">{t.why}</div>}
              {t.receiptId && <a className="chip" href={`#${t.receiptId}`}>{t.receiptId}</a>}
              <LazyJson summary="Show the request" value={t.args ?? {}} />
            </li>
          ))}
        </ul></>)}
      {v.claims.length > 0 && (<>
        <h4>{plural(v.claims.length, "finding")}</h4>
        <ul className="plain">{v.claims.map((c) => (
          <li key={c.seq}>{c.text} {c.sources.map((s) => <a key={s} className="chip" href={`#${s}`}>{s}</a>)}</li>))}</ul></>)}
      {v.objections.length > 0 && (<>
        <h4>Challenge</h4>
        <ul className="plain">{v.objections.map((o) => (
          <li key={o.id}>{o.resolved ? "Resolved" : "Still open"}: “{o.text}”{o.resolution && <div className="small">{o.resolution}</div>}</li>))}</ul></>)}
      {v.notes.length > 0 && (<><h4>Notes</h4><ul className="plain">{v.notes.map((n, i) => <li key={i}>{n}</li>)}</ul></>)}
      {v.events.length > 0 && (
        <LazyJson summary={`Show the raw events (${v.events.length})`} value={v.events.map((e) => ({ seq: e.sequence, type: e.type, ...e.payload }))} />)}
      {v.state === "idle" && v.events.length === 0 && <p className="muted">{model.finished ? "This station was not reached in this run." : "Nothing recorded yet."}</p>}
      {run?.variant === "single" && v.meta.id === "single" && <p className="small muted">Baseline variant: no skeptic and no separate specialists.</p>}
    </aside>
  );
}

function StepIcon({ back = false }: { back?: boolean }) {
  return <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path d={back ? "M12 2v12L5 8zM3 2h2v12H3z" : "M4 2v12l7-6zM11 2h2v12h-2z"} fill="currentColor" /></svg>;
}

/** The whole workspace: walkthrough and case form (public replay), replay controls, event lanes and station details. */
export function FloorWorkspace({ events, run, mode, label, tour, intro, note }: {
  events: EventEnvelope[]; run: Run | null; mode: "live" | "replay"; label?: string; tour?: TourStep[]; intro?: ReactNode; note?: ReactNode;
}) {
  const replay = useReplay(events.length);
  const [selected, setSelected] = useState<StationId | null>(null);
  const visible = useMemo(() => (mode === "replay" ? events.slice(0, replay.cursor) : events), [events, mode, replay.cursor]);
  const model = useMemo(() => deriveFloor(visible, run), [visible, run]);
  const guided = mode === "replay" && !!tour && tour.length > 0;
  const record = useMemo(() => (guided ? deriveCaseRecord(visible, run) : null), [guided, visible, run]);
  const [step, setStep] = useState<number | null>(null);
  const story = useRef<HTMLElement>(null);
  const shown = useRef(step);
  // Pressing a button here can remove or disable it. Pass keyboard focus to the next usable one instead of losing it.
  useEffect(() => {
    if (shown.current === step) return;
    shown.current = step;
    const at = document.activeElement;
    if (at && at !== document.body && !(at as HTMLButtonElement).disabled) return;
    story.current?.querySelector<HTMLButtonElement>(".btn-primary:not(:disabled), .btn:not(:disabled)")?.focus({ preventScroll: true });
  }, [step]);
  const goTo = (i: number) => {
    if (!tour) return;
    const s = tour[i];
    setStep(i);
    replay.seek(s.cursor);
    setSelected(s.station);
  };
  const station = step === null ? null : tour![step].station;
  const lit = (["triage", "investigator", "policy", "skeptic", "verifier"] as LampId[]).filter((id) => model.stations[id].state === "active" || station === id);
  // The lead's hand rests by the action it was last asked about, and leaves once the run is over.
  const asked = record?.actions.filter((a) => a.state !== "blank" && a.state !== "checked") ?? [];
  const hand = !asked.length || model.finished ? null : asked[asked.length - 1].text ? "letter" : "credit";
  return (
    <div className="floor-workspace">
      {guided && (
        <div className="stage">
          <div className="wrap stage-grid">
            <section className={`story${step === null ? "" : " stepping"}`} aria-label="Guided walkthrough" ref={story}>
              {step === null ? (
                <>
                  {intro}
                  <button type="button" className="btn btn-primary" onClick={() => goTo(0)}>Start the walkthrough</button>
                </>
              ) : (
                <>
                  <div className="story-text" aria-live="polite">
                    <p className="story-count">Step {step + 1} of {tour!.length}</p>
                    <h2>{tour![step].title}</h2>
                    <p>{tour![step].text}</p>
                  </div>
                  <div className="story-nav">
                    <button type="button" className="btn" onClick={() => goTo(step - 1)} disabled={step === 0}>Back</button>
                    <button type="button" className="btn btn-primary" onClick={() => goTo(step + 1)} disabled={step === tour!.length - 1}>Next</button>
                    <button type="button" className="btn btn-quiet" onClick={() => setStep(null)}>Close walkthrough</button>
                  </div>
                </>
              )}
            </section>
            {record && <CaseTable record={record} lit={lit} hand={hand} onPick={(id) => goTo(Math.max(0, tour!.findIndex((t) => t.station === id)))} />}
          </div>
          <div className="table-edge"><div className="wrap">{note}</div></div>
        </div>
      )}
      <div className={guided ? "wrap run-sheet" : "run-sheet"}>
        {guided && <h2>The whole run, event by event</h2>}
        {mode === "replay" ? (
          <div className="transport" role="group" aria-label="Replay controls">
            <div className="transport-buttons">
              <button type="button" className="btn btn-icon" onClick={() => replay.step(-1)} disabled={replay.cursor === 0} aria-label="Step back one event"><StepIcon back /></button>
              {replay.playing
                ? <button type="button" className="btn btn-primary" onClick={replay.pause}>Pause</button>
                : <button type="button" className="btn btn-primary" onClick={replay.atEnd ? replay.restart : replay.play}>{replay.atEnd ? "Replay again" : replay.cursor === 0 ? "Play" : "Resume"}</button>}
              <button type="button" className="btn btn-icon" onClick={() => replay.step(1)} disabled={replay.atEnd} aria-label="Step forward one event"><StepIcon /></button>
              <select value={replay.speed} onChange={(e) => replay.setSpeed(Number(e.target.value) as (typeof SPEEDS)[number])} aria-label="Replay speed">
                {SPEEDS.map((s) => <option key={s} value={s}>{s}× speed</option>)}
              </select>
            </div>
            <p className="small muted">{label ? `${label}. ` : ""}Shown at a fixed pace, not real time.</p>
            <label className="scrub"><span>Event {replay.cursor} of {events.length}</span>
              <input type="range" min={0} max={events.length} value={replay.cursor} onChange={(e) => replay.seek(Number(e.target.value))} aria-label="Replay position" />
            </label>
          </div>
        ) : (
          <p className="small muted">Live view: this follows the real run as its events arrive.</p>
        )}
        <div className="floor-grid">
          <Floor model={model} run={run} events={events} cursor={mode === "replay" ? replay.cursor : events.length}
            selected={selected} onSelect={setSelected} live={mode === "replay" && replay.playing ? "off" : "polite"} />
          <StationPanel model={model} id={selected} run={run} />
        </div>
      </div>
    </div>
  );
}
