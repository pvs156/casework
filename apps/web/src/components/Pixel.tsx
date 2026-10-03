"use client";

import type { StationId } from "@/lib/floor";

/** Original 12x12 pixel sprites drawn as SVG rects (no external art, so no asset-licence questions). */
type Palette = Record<string, string>;

function Sprite({ rows, palette, label }: { rows: string[]; palette: Palette; label: string }) {
  return (
    <svg className="sprite" viewBox="0 0 12 12" width="48" height="48" shapeRendering="crispEdges" role="img" aria-label={label}>
      {rows.flatMap((row, y) =>
        [...row].map((ch, x) => (ch === "." || !palette[ch] ? null : <rect key={`${x}-${y}`} x={x} y={y} width="1" height="1" fill={palette[ch]} />)),
      )}
    </svg>
  );
}

const AGENT = [
  ".....aa.....",
  ".....aa.....",
  "..bbbbbbbb..",
  ".bccccccccb.",
  ".bcwwccwwcb.",
  ".bcwwccwwcb.",
  ".bccccccccb.",
  "..bbbbbbbb..",
  "...dddddd...",
  "..deeeeeed..",
  "..deeffeed..",
  "...dddddd...",
];
const GLASSES = [...AGENT.slice(0, 4), ".bgggccgggb.", ".bgwgggwggb.", ...AGENT.slice(6)];
const HUMAN = [
  "....hhhh....",
  "...hhhhhh...",
  "...ssssss...",
  "...swssws...",
  "...ssssss...",
  "....ssss....",
  "..tttrrttt..",
  ".ttttrrtttt.",
  ".ttttrrtttt.",
  ".ttttrrtttt.",
  "..tt....tt..",
  "..kk....kk..",
];
const CABINET = [
  "..mmmmmmmm..",
  "..mddddddm..",
  "..mdllllldm.",
  "..mddddddm..",
  "..mmmmmmmm..",
  "..mddddddm..",
  "..mdllllldm.",
  "..mddddddm..",
  "..mmmmmmmm..",
  "..mddddddm..",
  "..mdllllldm.",
  "..mmmmmmmm..",
];
const TERMINAL = [
  "............",
  ".mmmmmmmmmm.",
  ".mgggggggqm.",
  ".mgcccgggqm.",
  ".mgggggcggm.",
  ".mgccggggqm.",
  ".mgggggggqm.",
  ".mmmmmmmmmm.",
  "....mmmm....",
  "...mmmmmm...",
  "..mmmmmmmm..",
  "............",
];
const gate = (open: boolean) => [
  open ? "...r........" : "............",
  open ? "...rr..pp..." : ".pp......pp.",
  open ? ".pp.rr...pp." : ".pp......pp.",
  open ? ".pp..rr..pp." : ".pp......pp.",
  open ? ".pp...rr.pp." : ".pprrrrrrrpp",
  open ? ".pp......pp." : ".pprwrwrwrpp",
  open ? ".pp......pp." : ".pprrrrrrrpp",
  ".pp......pp.",
  ".pp......pp.",
  ".pp......pp.",
  ".pp......pp.",
  ".pppppppppp.",
];

const PALETTES: Record<string, Palette> = {
  triage: { a: "#f2b134", b: "#37507a", c: "#8fb5f0", w: "#10213f", d: "#37507a", e: "#5b86c7", f: "#f2b134" },
  investigator: { a: "#e45858", b: "#2f5a45", c: "#8ad6a5", w: "#0f2a1c", d: "#2f5a45", e: "#4e9b72", f: "#e8eef0" },
  policy: { a: "#9b6bd6", b: "#4a3a78", c: "#c6b2f0", w: "#1f1440", d: "#4a3a78", e: "#7a63b8", f: "#f2d56a" },
  skeptic: { a: "#f08a3c", b: "#6a3a2a", c: "#f1c3a3", w: "#2a140c", g: "#222", d: "#6a3a2a", e: "#b8654a", f: "#f08a3c" },
  resolution: { a: "#3bb0c4", b: "#1f5a68", c: "#9fe0ec", w: "#0b2b33", d: "#1f5a68", e: "#3b8fa3", f: "#f2f2f2" },
  single: { a: "#c0c0c0", b: "#4d4d58", c: "#cfd3dc", w: "#16161c", d: "#4d4d58", e: "#8a8fa0", f: "#f2b134" },
  lead: { h: "#3b2a20", s: "#f0c8a0", w: "#222", t: "#2b3a55", r: "#d24b4b", k: "#222" },
  records: { m: "#7d6a4f", d: "#a8946f", l: "#e9dcc0" },
  policyArchive: { m: "#5a5f7d", d: "#868cab", l: "#e3e6f5" },
  execute: { m: "#454a55", g: "#0f2a1c", c: "#69e39a", q: "#2a2f38" },
};

export function StationSprite({ id, state }: { id: StationId | "records" | "policyArchive"; state?: string }) {
  switch (id) {
    case "skeptic": return <Sprite rows={GLASSES} palette={PALETTES.skeptic} label="Skeptic agent" />;
    case "lead": return <Sprite rows={HUMAN} palette={PALETTES.lead} label="Support lead (human)" />;
    case "verifier": {
      const open = state === "done";
      return <Sprite rows={gate(open)} palette={{ p: "#6b7280", r: state === "blocked" ? "#d24b4b" : open ? "#3fae6a" : "#d9a441", w: "#f2f2f2" }}
        label={`Verifier gate, ${open ? "open" : state === "blocked" ? "closed, blocked" : "closed"}`} />;
    }
    case "execute": return <Sprite rows={TERMINAL} palette={PALETTES.execute} label="Simulated execution terminal" />;
    case "records": return <Sprite rows={CABINET} palette={PALETTES.records} label="Records archive" />;
    case "policyArchive": return <Sprite rows={CABINET} palette={PALETTES.policyArchive} label="Policy library" />;
    default: return <Sprite rows={AGENT} palette={PALETTES[id] ?? PALETTES.single} label={`${id} agent`} />;
  }
}
