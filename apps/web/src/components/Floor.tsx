"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type { EventEnvelope, Run } from "@/lib/api";
import type { TourStep } from "@/lib/tour";
import { SPEEDS, useReplay } from "@/lib/useReplay";
import {
  STATE_LABEL, deriveFloor, parallelWith, visibleStations, type FloorModel, type StationId, type StationState, type StationView,
} from "@/lib/floor";
import { LazyJson } from "./LazyJson";
import { StationSprite } from "./Pixel";

/** Canvas coordinates (1000 x 520). The picture is a view of the recorded events, not a separate simulation. */
const POS: Record<string, [number, number]> = {
  triage: [90, 260], investigator: [300, 190], policy: [300, 350], skeptic: [520, 260], resolution: [720, 260], single: [520, 260],
  verifier: [880, 120], lead: [880, 260], execute: [880, 400], records: [300, 55], policyArchive: [300, 475],
};
const EDGES: [string, string][] = [
  ["triage", "investigator"], ["triage", "policy"], ["investigator", "skeptic"], ["policy", "skeptic"], ["skeptic", "resolution"],
  ["resolution", "verifier"], ["verifier", "lead"], ["lead", "execute"], ["single", "verifier"], ["records", "investigator"], ["policyArchive", "policy"],
];
const ICON: Record<StationState, string> = { idle: "○", active: "●", done: "✓", skipped: "–", blocked: "✕", waiting: "⏸" };

const pct = (x: number, y: number) => ({ left: x, top: y }); // logical px inside the fixed 1000 x 520 design canvas

/** Scale the fixed-size canvas to its container so stations never overlap at any width. */
function useFit() {
  const ref = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const fit = () => setScale(Math.max(0.5, Math.min(1.25, el.clientWidth / 1000)));
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return { ref, scale };
}

function StationButton({ view, selected, onSelect, parallel }: { view: StationView; selected: boolean; onSelect: () => void; parallel: boolean }) {
  const { meta, state } = view;
  return (
    <button type="button" className={`station st-${state} st-${meta.kind}${selected ? " selected" : ""}`} onClick={onSelect} aria-pressed={selected}
      aria-label={`${meta.label}: ${STATE_LABEL[state]}. ${view.toolCalls.length} tool calls. Select for details.`} data-station={meta.id} data-state={state}>
      <StationSprite id={meta.id} state={state} />
      <span className="st-name">{meta.label}</span>
      <span className={`st-state badge st-badge-${state}`}><span aria-hidden="true">{ICON[state]}</span> {STATE_LABEL[state]}</span>
      {view.durationMs !== null && state === "done" && <span className="st-ms">{view.durationMs < 1000 ? `${Math.round(view.durationMs)} ms` : `${(view.durationMs / 1000).toFixed(1)} s`}</span>}
      {parallel && <span className="st-par">ran in parallel</span>}
    </button>
  );
}

function Archive({ id, label, reads, active }: { id: "records" | "policyArchive"; label: string; reads: number; active: boolean }) {
  const [x, y] = POS[id];
  return (
    <div className={`archive${active ? " active" : ""}`} style={pct(x, y)} data-archive={id}>
      <StationSprite id={id} />
      <span className="st-name">{label}</span>
      <span className="small muted">{reads} read{reads === 1 ? "" : "s"}{active ? " · open now" : ""}</span>
    </div>
  );
}

function FlightCard({ model, single, reduced }: { model: FloorModel; single: boolean; reduced: boolean }) {
  const f = model.activeFlight;
  const [landed, setLanded] = useState(reduced);
  useEffect(() => {
    if (!f) return;
    if (reduced) { setLanded(true); return; }
    setLanded(false);
    const id = setTimeout(() => setLanded(true), 40); // not rAF: it is paused in background tabs and the card would never land
    return () => clearTimeout(id);
  }, [f?.id, reduced]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!f) return null;
  const from = POS[f.from === "records" ? "records" : "policyArchive"];
  const to = POS[single ? "single" : f.to];
  const at = landed ? to : from;
  return (
    <div className={`flight${landed ? " landed" : ""}`} style={pct(at[0], at[1])} data-flight={f.id} role="img" aria-label={`Evidence card: ${f.label}`}>
      <span className="flight-tag">{f.from === "records" ? "record" : "policy"}</span> {f.label}
    </div>
  );
}

export function Floor({ model, run, selected, onSelect, live }: {
  model: FloorModel; run?: Pick<Run, "variant"> | null; selected: StationId | null; onSelect: (id: StationId) => void; live: "off" | "polite";
}) {
  const vis = visibleStations(run);
  const ids = new Set<string>(vis.map((v) => v.id));
  const single = run?.variant === "single";
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const q = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    setReduced(!!q?.matches);
  }, []);
  const parallelIds = new Set(model.parallel.flat());
  const { ref, scale } = useFit();

  const edges = EDGES.filter(([a, b]) => (ids.has(a) || a === "records" || a === "policyArchive") && (ids.has(b)));
  return (
    <section className="floor-wrap" aria-label="Casework floor: a live view of the agents' work">
      <p className="floor-caption" role="status" aria-live={live}>{model.narration || "Nothing has happened yet."}</p>
      <div className="floor-scale" ref={ref} style={{ height: 520 * scale }}>
      <div className="floor-canvas" data-testid="floor-canvas" style={{ transform: `scale(${scale})` }}>
        <svg className="floor-lines" viewBox="0 0 1000 520" preserveAspectRatio="none" aria-hidden="true">
          {edges.map(([a, b]) => {
            const [x1, y1] = POS[a], [x2, y2] = POS[b];
            const src = model.stations[a as StationId];
            const on = src ? src.state === "done" : a === "records" ? model.archives.records.reads > 0 : model.archives.policy.reads > 0;
            return <line key={`${a}-${b}`} x1={x1} y1={y1} x2={x2} y2={y2} className={on ? "edge on" : "edge"} />;
          })}
        </svg>
        <Archive id="records" label="Records" reads={model.archives.records.reads} active={model.archives.records.active} />
        {!single && <Archive id="policyArchive" label="Policy library" reads={model.archives.policy.reads} active={model.archives.policy.active} />}
        {vis.map((m) => {
          const [x, y] = POS[m.id];
          return (
            <div key={m.id} className="st-slot" style={pct(x, y)}>
              <StationButton view={model.stations[m.id]} selected={selected === m.id} onSelect={() => onSelect(m.id)} parallel={parallelIds.has(m.id)} />
            </div>
          );
        })}
        <FlightCard model={model} single={single} reduced={reduced} />
      </div>
      </div>
      <ol className="floor-list" aria-label="Stations in order">
        {vis.map((m) => (
          <li key={m.id}><StationButton view={model.stations[m.id]} selected={selected === m.id} onSelect={() => onSelect(m.id)} parallel={parallelIds.has(m.id)} /></li>
        ))}
      </ol>
    </section>
  );
}

export function StationPanel({ model, id, run }: { model: FloorModel; id: StationId | null; run?: Pick<Run, "variant"> | null }) {
  if (!id) return <aside className="card station-panel"><h3>Pick a station</h3><p className="muted">Click any agent, gate or desk to see its actual tool calls, receipts, objections and time spent.</p></aside>;
  const v = model.stations[id];
  const par = parallelWith(model, id).map((p) => model.stations[p].meta.label);
  return (
    <aside className="card station-panel" aria-label={`${v.meta.label} details`}>
      <h3>{v.meta.label} <span className={`badge st-badge-${v.state}`}><span aria-hidden="true">{ICON[v.state]}</span> {STATE_LABEL[v.state]}</span></h3>
      <p className="small">{v.meta.role}</p>
      <dl>
        <dt>Time spent</dt><dd>{v.durationMs === null ? "-" : v.durationMs < 1000 ? `${Math.round(v.durationMs)} ms` : `${(v.durationMs / 1000).toFixed(2)} s`} <span className="muted small">(recorded)</span></dd>
        {v.usage && (<>
          <dt>Model calls</dt><dd>{v.usage.model_calls ?? 0}{v.usage.input_tokens ? ` · ${v.usage.input_tokens} in / ${v.usage.output_tokens ?? 0} out tokens` : ""}</dd>
          <dt>Tool calls</dt><dd>{v.usage.tool_calls ?? 0}</dd></>)}
        {par.length > 0 && (<><dt>Parallel</dt><dd>Ran at the same time as {par.join(", ")} (the recorded events overlap).</dd></>)}
      </dl>
      {v.toolCalls.length > 0 && (<>
        <h4>Tool calls</h4>
        <ul className="plain" data-testid="station-toolcalls">
          {v.toolCalls.map((t) => (
            <li key={t.seq}>
              {t.error ? "✕" : "✓"} <strong>{t.tool}</strong>{t.error ? ` failed: ${t.error}` : ""}{t.ms !== undefined ? ` · ${t.ms} ms` : ""}
              {t.why && <div className="small muted">{t.why}</div>}
              {t.receiptId && <a className="chip" href={`#${t.receiptId}`}>{t.receiptId}</a>}
              <LazyJson summary="request" value={t.args ?? {}} />
            </li>
          ))}
        </ul></>)}
      {v.claims.length > 0 && (<>
        <h4>Claims it produced</h4>
        <ul className="plain">{v.claims.map((c) => (
          <li key={c.seq}>• {c.text} {c.sources.map((s) => <a key={s} className="chip" href={`#${s}`}>{s}</a>)}</li>))}</ul></>)}
      {v.objections.length > 0 && (<>
        <h4>Objections</h4>
        <ul className="plain">{v.objections.map((o) => (
          <li key={o.id}>{o.resolved ? "✓ Resolved" : "! Open"}: “{o.text}”{o.resolution && <div className="small">{o.resolution}</div>}</li>))}</ul></>)}
      {v.notes.length > 0 && (<><h4>Notes</h4><ul>{v.notes.map((n, i) => <li key={i} className="small">{n}</li>)}</ul></>)}
      {v.events.length > 0 && (
        <LazyJson summary={`raw events (${v.events.length})`} value={v.events.map((e) => ({ seq: e.sequence, type: e.type, ...e.payload }))} />)}
      {v.state === "idle" && v.events.length === 0 && <p className="muted small">{model.finished ? "This station was not reached in this run." : "Nothing recorded yet."}</p>}
      {run?.variant === "single" && v.meta.id === "single" && <p className="small muted">Baseline variant: no skeptic and no separate specialists.</p>}
    </aside>
  );
}

/** The whole workspace: floor + station panel + (in replay mode) transport controls. */
export function FloorWorkspace({ events, run, mode, label, tour }: {
  events: EventEnvelope[]; run: Run | null; mode: "live" | "replay"; label?: string; tour?: TourStep[];
}) {
  const replay = useReplay(events.length);
  const [selected, setSelected] = useState<StationId | null>(null);
  const visible = useMemo(() => (mode === "replay" ? events.slice(0, replay.cursor) : events), [events, mode, replay.cursor]);
  const model = useMemo(() => deriveFloor(visible, run), [visible, run]);
  const [step, setStep] = useState<number | null>(null);
  const goTo = (i: number) => {
    if (!tour) return;
    const s = tour[i];
    setStep(i);
    replay.seek(s.cursor);
    setSelected(s.station);
  };
  return (
    <div className="floor-workspace">
      {mode === "replay" && tour && tour.length > 0 && (
        <section className="card tour" aria-label="Guided walkthrough">
          {step === null ? (
            <div className="row">
              <div className="grow"><strong>Guided walkthrough.</strong> <span className="small">{tour.length} steps through Maya's case: the claim, the pending authorization, the skeptic's challenge, the verifier, and the lead's approval of a simulated credit.</span></div>
              <button type="button" className="btn btn-primary" onClick={() => goTo(0)}>Start the walkthrough</button>
            </div>
          ) : (
            <>
              <p className="small muted">Step {step + 1} of {tour.length}</p>
              <h2 className="tour-title">{tour[step].title}</h2>
              <p>{tour[step].text}</p>
              <div className="row">
                <button type="button" className="btn" onClick={() => goTo(step - 1)} disabled={step === 0}>Back</button>
                <button type="button" className="btn btn-primary" onClick={() => goTo(step + 1)} disabled={step === tour.length - 1}>Next</button>
                <button type="button" className="btn" onClick={() => setStep(null)}>Close walkthrough</button>
              </div>
            </>
          )}
        </section>
      )}
      {mode === "replay" ? (
        <div className="card replay-bar" role="group" aria-label="Replay controls">
          <p className="small"><strong>Replay</strong>{label ? ` of ${label}` : ""}. Events are shown at a fixed pace, not real time; recorded durations are in the station panel.</p>
          <div className="row">
            <button type="button" className="btn" onClick={() => replay.step(-1)} disabled={replay.cursor === 0} aria-label="Step back one event">◀</button>
            {replay.playing
              ? <button type="button" className="btn btn-primary" onClick={replay.pause}>Pause</button>
              : <button type="button" className="btn btn-primary" onClick={replay.atEnd ? replay.restart : replay.play}>{replay.atEnd ? "Replay again" : replay.cursor === 0 ? "Play" : "Resume"}</button>}
            <button type="button" className="btn" onClick={() => replay.step(1)} disabled={replay.atEnd} aria-label="Step forward one event">▶</button>
            <label className="small">Speed{" "}
              <select value={replay.speed} onChange={(e) => replay.setSpeed(Number(e.target.value) as (typeof SPEEDS)[number])} aria-label="Replay speed">
                {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
              </select>
            </label>
            <label className="grow small">Event {replay.cursor} of {events.length}
              <input type="range" min={0} max={events.length} value={replay.cursor} onChange={(e) => replay.seek(Number(e.target.value))} aria-label="Replay position" />
            </label>
          </div>
        </div>
      ) : (
        <p className="small muted">Live view: this follows the real run as its events arrive.</p>
      )}
      <div className="floor-grid">
        <Floor model={model} run={run} selected={selected} onSelect={setSelected} live={mode === "replay" && replay.playing ? "off" : "polite"} />
        <StationPanel model={model} id={selected} run={run} />
      </div>
    </div>
  );
}
