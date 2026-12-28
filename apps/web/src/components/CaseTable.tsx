"use client";

import { useEffect, useState, type ReactNode } from "react";
import type { CaseRecord, FormAction } from "@/lib/caseRecord";
import type { StationId } from "@/lib/floor";

/**
 * The case laid out on a table. Every agent is a lamp and its light falls on what it is reading (Maya ordered a desk
 * lamp). The only person at the table is the support lead, whose hand holds the stamp. What is lit, shown or stamped
 * comes from the recorded events; the same state is written out as a list for screen readers.
 */
export type LampId = "triage" | "investigator" | "policy" | "skeptic" | "verifier";
type Item = "parcel" | "payA" | "payB" | "polA" | "polB" | "credit" | "letter";
interface Lamp { base: [number, number]; elbow: [number, number]; head: [number, number]; pool: [number, number, number, number]; label: [number, number] }
interface Plan { w: number; h: number; k: number; items: Record<Item, [number, number]>; lamps: Record<LampId, Lamp>; hand: { credit: [number, number]; letter: [number, number]; rest: [number, number] } }

const NAMES: Record<LampId, string> = { triage: "Triage", investigator: "Investigator", policy: "Policy researcher", skeptic: "Skeptic", verifier: "Verifier" };
const LAMPS = Object.keys(NAMES) as LampId[];

const WIDE: Plan = {
  w: 900, h: 740, k: 1,
  items: { parcel: [225, 170], polA: [540, 155], polB: [688, 165], payA: [330, 385], payB: [590, 385], credit: [330, 575], letter: [590, 575] },
  lamps: {
    triage: { base: [40, 330], elbow: [22, 200], head: [66, 70], pool: [225, 170, 142, 112], label: [66, 356] },
    investigator: { base: [60, 520], elbow: [20, 440], head: [96, 420], pool: [455, 385, 285, 104], label: [16, 562] },
    policy: { base: [852, 210], elbow: [880, 110], head: [828, 44], pool: [612, 160, 172, 122], label: [752, 248] },
    skeptic: { base: [850, 470], elbow: [886, 400], head: [800, 330], pool: [590, 385, 142, 92], label: [806, 508] },
    verifier: { base: [840, 690], elbow: [882, 620], head: [800, 600], pool: [460, 575, 270, 100], label: [780, 728] },
  },
  hand: { credit: [330, 686], letter: [590, 690], rest: [460, 694] },
};
const TALL: Plan = {
  w: 375, h: 424, k: 0.56,
  items: { parcel: [92, 72], polA: [232, 68], polB: [312, 72], payA: [112, 206], payB: [262, 206], credit: [112, 322], letter: [262, 322] },
  lamps: {
    triage: { base: [16, 142], elbow: [5, 82], head: [18, 20], pool: [92, 72, 78, 58], label: [36, 144] },
    investigator: { base: [16, 270], elbow: [4, 230], head: [18, 238], pool: [187, 206, 166, 52], label: [36, 272] },
    policy: { base: [358, 142], elbow: [371, 70], head: [356, 16], pool: [272, 70, 90, 60], label: [223, 144] },
    skeptic: { base: [358, 270], elbow: [371, 214], head: [354, 168], pool: [262, 206, 84, 50], label: [284, 272] },
    verifier: { base: [358, 382], elbow: [371, 334], head: [354, 330], pool: [187, 322, 158, 52], label: [281, 384] },
  },
  hand: { credit: [112, 384], letter: [226, 384], rest: [130, 388] },
};

function usePlan(): Plan {
  const [tall, setTall] = useState(false);
  useEffect(() => {
    const q = window.matchMedia?.("(max-width: 600px)");
    if (!q) return;
    const read = () => setTall(q.matches);
    read();
    q.addEventListener("change", read);
    return () => q.removeEventListener("change", read);
  }, []);
  return tall ? TALL : WIDE;
}

/** The beam: from the two edges of the shade to where straight lines touch the pool of light. */
function beam({ head: [hx, hy], pool: [x, y, rx, ry] }: Lamp, k: number) {
  const len = Math.hypot(x - hx, y - hy) || 1;
  const dx = (x - hx) / len, dy = (y - hy) / len;
  const px = -dy, py = dx;
  const m = Math.hypot(rx * px, ry * py) || 1;
  const sx = (rx * rx * px) / m, sy = (ry * ry * py) / m;
  const f = 24 * k, half = 27 * k;
  const p = [[hx + dx * f + px * half, hy + dy * f + py * half], [x + sx, y + sy], [x - sx, y - sy], [hx + dx * f - px * half, hy + dy * f - py * half]];
  return { d: `M${p.map((q) => q.map((n) => n.toFixed(1)).join(" ")).join("L")}Z`, angle: (Math.atan2(dy, dx) * 180) / Math.PI };
}

function Light({ lamp, id, on, k }: { lamp: Lamp; id: LampId; on: boolean; k: number }) {
  const [x, y, rx, ry] = lamp.pool;
  return (
    <g className="light" data-lamp={id} data-lit={on}>
      <path d={beam(lamp, k).d} className="light-beam" />
      <ellipse cx={x} cy={y} rx={rx} ry={ry} className="light-pool" />
    </g>
  );
}

function LampShape({ lamp, id, k }: { lamp: Lamp; id: LampId; k: number }) {
  const { base: [bx, by], elbow: [ex, ey], head: [hx, hy] } = lamp;
  return (
    <g className={`lamp lamp-${id}`}>
      <ellipse cx={bx} cy={by} rx={34 * k} ry={15 * k} className="lamp-paint" />
      <path d={`M${bx} ${by}L${ex} ${ey}L${hx} ${hy}`} className="lamp-arm" strokeWidth={8 * k} />
      <circle cx={ex} cy={ey} r={9 * k} className="lamp-joint" />
      <g transform={`translate(${hx} ${hy}) rotate(${beam(lamp, k).angle}) scale(${k})`}>
        <path d="M-34 -9H-22L22 -34V34L-22 9H-34Z" className="lamp-paint" strokeLinejoin="round" />
        <path d="M22 -34Q32 0 22 34Z" className="lamp-bulb" />
      </g>
    </g>
  );
}

function Thing({ id, at, k, lit, shown = true, tilt = 0, children }: { id: Item; at: [number, number]; k: number; lit: boolean; shown?: boolean; tilt?: number; children: ReactNode }) {
  return (
    <g data-item={id} data-shown={shown} className={`thing${lit ? " thing-lit" : ""}`} style={{ transform: `translate(${at[0]}px, ${at[1] + (shown ? 0 : 30 * k)}px) scale(${k}) rotate(${tilt}deg)` }}>
      {children}
    </g>
  );
}

function StampMark({ a }: { a: FormAction | undefined }) {
  if (!a || (a.state !== "approve" && a.state !== "reject")) return null;
  const no = a.state === "reject";
  return (
    <g className={`stamped${no ? " stamped-no" : ""}`}>
      <g transform={no ? "translate(6 14) rotate(-9)" : "translate(82 -30) rotate(-6)"}>
        <rect x="-74" y="-22" width="148" height="44" rx="5" /><text y="10" textAnchor="middle">{no ? "Rejected" : "Approved"}</text>
      </g>
    </g>
  );
}

function Hand({ at, k }: { at: [number, number]; k: number }) {
  return (
    <g className="hand" style={{ transform: `translate(${at[0]}px, ${at[1]}px) scale(${k})` }}>
      <path d="M-46 72L-60 300H66L50 72Z" className="sleeve" />
      <rect x="-50" y="60" width="104" height="26" rx="4" className="cuff" />
      <rect x="-15" y="-34" width="30" height="50" rx="12" className="stamp-handle" />
      <rect x="-48" y="-52" width="96" height="24" rx="4" className="stamp-foot" />
      <path d="M-38 62C-46 40 -46 18 -38 4C-32 -7 -16 -8 -10 -3C2 -10 12 -8 18 -2C30 -6 42 2 44 16C46 34 46 50 42 62Z" className="skin" />
      <path d="M-10 -3C-13 8 -13 18 -11 27M18 -2C15 8 15 18 17 27" className="knuckle" />
      <path d="M-38 20C-22 14 4 22 6 34C7 44 -10 46 -22 42" className="skin thumb" />
    </g>
  );
}

export function CaseTable({ record, lit, hand, onPick }: {
  record: CaseRecord; lit: LampId[]; hand: "credit" | "letter" | null; onPick: (id: StationId) => void;
}) {
  const plan = usePlan();
  const { k, items } = plan;
  const on = (...ids: LampId[]) => ids.some((i) => lit.includes(i));
  const [a, b] = record.payments;
  const credit = record.actions.find((x) => x.amount), letter = record.actions.find((x) => x.text);
  const proposed = (x?: FormAction) => !!x && x.state !== "blank";
  const handAt = plan.hand[hand ?? "rest"];
  const at = (x: number, y: number) => ({ left: `${(100 * x) / plan.w}%`, top: `${(100 * y) / plan.h}%` });
  const slip = (p: typeof a, id: "payA" | "payB") => p && (
    <Thing id={id} at={items[id]} k={k} tilt={id === "payA" ? -2 : 2} lit={on("investigator") || (id === "payB" && on("skeptic"))}>
      <rect x="-112" y="-62" width="224" height="124" className={`paper${p.finding === "hold" ? " paper-hold" : ""}`} />
      <text x="-96" y="-32" className="t-small">{p.date}</text>
      <text x="-96" y="20" className="t-big">{p.amount}</text>
      <text x="-96" y="47" className="t-small t-strong">{p.finding === "hold" ? "Only a hold" : p.finding ? "Charged" : ""}</text>
    </Thing>
  );
  const says = { blank: "nothing proposed yet", checked: "passed the code check", waiting: "waiting for the support lead", approve: "approved", reject: "rejected", revise: "sent back" } as const;
  return (
    <section className="table" aria-label="Maya's case on the table">
      <svg viewBox={`0 0 ${plan.w} ${plan.h}`} aria-hidden="true">
        {LAMPS.map((id) => <Light key={id} id={id} lamp={plan.lamps[id]} on={on(id)} k={k} />)}

        <Thing id="parcel" at={items.parcel} k={k} tilt={-3} lit={on("triage")}>
          <rect x="-108" y="-78" width="216" height="156" className="box" />
          <rect x="-15" y="-78" width="30" height="156" className="tape" />
          <rect x="-92" y="-24" width="146" height="86" className="paper" />
          <text x="-80" y="4" className="t-small t-strong">Maya Chen</text>
          <text x="-80" y="28" className="t-small">Desk lamp,</text>
          <text x="-80" y="49" className="t-small">LED bulbs</text>
          {record.daysLate !== null && (
            <g className="late" transform="translate(56 -56) rotate(9)"><rect x="-66" y="-21" width="132" height="42" rx="21" /><text y="8" textAnchor="middle" className="t-mid">{record.daysLate} days late</text></g>
          )}
        </Thing>

        {record.policies.slice(0, 2).map((p, i) => (
          <Thing key={p.version} id={i ? "polB" : "polA"} at={items[i ? "polB" : "polA"]} k={k} tilt={i ? 4 : -1} lit={on("policy")}>
            <g opacity={record.policyChecked && !p.applies ? 0.7 : 1}>
              <rect x="-62" y="-84" width="124" height="168" rx="3" className="booklet" />
              <rect x="-62" y="-84" width="14" height="168" className="spine" />
              <text x="-38" y="-50" className="t-small">Policy</text>
              <text x="-38" y="8" className="t-big">{p.version}</text>
              {record.policyChecked && <text x="-38" y="44" className="t-small t-strong">{p.applies ? "In force" : "Too new"}</text>}
            </g>
          </Thing>
        ))}

        {slip(a, "payA")}
        {slip(b, "payB")}

        <Thing id="credit" at={items.credit} k={k} tilt={1} lit={on("verifier") || hand === "credit"} shown={proposed(credit)}>
          <path d="M-112 -54H112V-14A14 14 0 0 0 112 14V54H-112V14A14 14 0 0 0 -112 -14Z" className="paper" />
          <text x="-86" y="-22" className="t-small">Store credit</text>
          <text x="-86" y="30" className="t-big">{credit?.amount}</text>
          <StampMark a={credit} />
        </Thing>
        <Thing id="letter" at={items.letter} k={k} tilt={-2} lit={on("verifier") || hand === "letter"} shown={proposed(letter)}>
          <rect x="-104" y="-62" width="208" height="124" className="paper" />
          <text x="-86" y="-32" className="t-small t-strong">Hi Maya,</text>
          <path d="M-86 -10H80M-86 12H72M-86 34H30" className="writing" />
          <StampMark a={letter} />
        </Thing>

        {LAMPS.map((id) => <LampShape key={id} id={id} lamp={plan.lamps[id]} k={k} />)}
        <Hand at={handAt} k={k} />
      </svg>
      {LAMPS.map((id) => (
        <button key={id} type="button" className={`lamp-name${on(id) ? " on" : ""}`} style={at(...plan.lamps[id].label)} onClick={() => onPick(id)}>{NAMES[id]}</button>
      ))}
      <button type="button" className={`lamp-name hand-name${hand ? " on" : ""}`} style={at(handAt[0] + 70 * k, handAt[1] + 38 * k)} onClick={() => onPick("lead")}>Support lead</button>
      <ul className="sr-only" aria-label="What is on the table">
        <li>Parcel, {record.items}: promised {record.promised}, arrived {record.delivered}{record.daysLate !== null ? `, ${record.daysLate} days late` : ""}</li>
        {record.payments.map((p) => <li key={p.id}>{p.date} payment of {p.amount}: {p.finding === "hold" ? "only a hold, not a charge" : p.finding ? "charged" : "not checked yet"}</li>)}
        {record.policyChecked && record.policies.map((p) => <li key={p.version}>Late delivery policy version {p.version}: {p.applies ? `applies, ${p.threshold} days late earns ${p.credit}` : `starts ${p.from}, so it cannot be used`}</li>)}
        {record.challenge && <li>Skeptic’s challenge: {record.challenge.resolved ? "answered" : "open"}</li>}
        {credit && <li>{credit.amount} store credit: {says[credit.state]}</li>}
        {letter && <li>Message to Maya: {says[letter.state]}</li>}
      </ul>
    </section>
  );
}
