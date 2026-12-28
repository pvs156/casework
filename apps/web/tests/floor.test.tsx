import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import maya from "../public/replays/maya-run.json";
import { FloorWorkspace } from "@/components/Floor";
import ReplayPage from "@/app/replay/page";
import type { EventEnvelope, Run } from "@/lib/api";
import { deriveFloor, parallelWith, visibleStations } from "@/lib/floor";

vi.mock("next/link", () => ({ default: ({ href, children, ...p }: any) => <a href={href} {...p}>{children}</a> }));

const events = maya.events as unknown as EventEnvelope[];
const run = maya.run as unknown as Run;

function ev(sequence: number, type: string, node: string, payload: any = {}): EventEnvelope {
  return { run_id: "r", sequence, node, type, timestamp: "", trace_id: "", schema_version: "1", payload };
}

describe("deriveFloor on the real recorded Maya run", () => {
  const m = deriveFloor(events, run);

  it("ends with every working station done and the run completed", () => {
    for (const id of ["triage", "investigator", "policy", "skeptic", "resolution", "verifier", "lead", "execute"] as const) {
      expect(m.stations[id].state, id).toBe("done");
    }
    expect(m.stations.single.state).toBe("idle");
    expect(m.finished).toBe(true);
    expect(m.finalStatus).toBe("completed");
  });

  it("shows role separation: each station lists only its own real tool calls", () => {
    const inv = m.stations.investigator.toolCalls.map((t) => t.tool);
    expect(inv).toEqual(expect.arrayContaining(["get_order", "list_payments", "get_shipment", "get_ticket_history"]));
    expect(inv).not.toContain("search_policy");
    expect(m.stations.policy.toolCalls.every((t) => t.tool === "search_policy")).toBe(true);
    expect(m.stations.skeptic.toolCalls.map((t) => t.tool)).toContain("list_payments"); // the follow-up re-read
    expect(m.stations.execute.toolCalls.some((t) => t.tool === "issue_credit")).toBe(true);
    expect(m.stations.triage.toolCalls).toHaveLength(0);
    for (const t of m.stations.investigator.toolCalls) expect(t.receiptId).toMatch(/^rcpt_/);
  });

  it("carries the skeptic's resolved objection and the lead's decisions", () => {
    expect(m.stations.skeptic.objections.length).toBeGreaterThan(0);
    expect(m.stations.skeptic.objections.every((o) => o.resolved)).toBe(true);
    expect(m.stations.lead.notes.join(" ")).toMatch(/approve/);
    expect(m.stations.lead.notes.join(" ")).toMatch(/reject/);
    expect(m.stations.execute.notes.join(" ")).toMatch(/Executed issue credit/);
  });

  it("reports parallel work for investigator and policy only because the recorded events overlap", () => {
    expect(parallelWith(m, "investigator")).toEqual(["policy"]);
    expect(m.parallel.some(([a, b]) => a === "triage" || b === "skeptic" || b === "verifier")).toBe(false);
  });

  it("creates one evidence flight per claim, from the right archive to the decision desk", () => {
    const claims = m.stations.investigator.claims.length + m.stations.policy.claims.length;
    expect(m.flights).toHaveLength(claims);
    expect(m.flights.some((f) => f.from === "records") && m.flights.some((f) => f.from === "policy")).toBe(true);
    expect(m.flights.every((f) => f.to === "resolution")).toBe(true);
  });

  it("never shows a station as active in a finished run", () => {
    expect(Object.values(m.stations).some((s) => s.state === "active" || s.state === "waiting")).toBe(false);
  });
});

describe("deriveFloor never invents progress", () => {
  it("is active between node_started and node_completed, both investigators at once when started before either finished", () => {
    const upto = events.findIndex((e) => e.type === "node_completed" && e.node === "investigate");
    const m = deriveFloor(events.slice(0, upto), run);
    expect(m.stations.investigator.state).toBe("active");
    expect(m.stations.policy.state === "active" || m.stations.policy.state === "done").toBe(true);
    expect(m.stations.skeptic.state).toBe("idle");
    expect(m.narration.length).toBeGreaterThan(0);
  });

  it("reports sequential stations as NOT parallel", () => {
    const m = deriveFloor([
      ev(1, "node_started", "investigate"), ev(2, "node_completed", "investigate", { duration_ms: 5 }),
      ev(3, "node_started", "policy_research"), ev(4, "node_completed", "policy_research", { duration_ms: 5 }),
    ]);
    expect(m.parallel).toEqual([]);
  });

  it("reports overlapping stations as parallel and an unfinished overlap while both are open", () => {
    const m = deriveFloor([ev(1, "node_started", "investigate"), ev(2, "node_started", "policy_research"), ev(3, "node_completed", "investigate")]);
    expect(parallelWith(m, "policy")).toEqual(["investigator"]);
    expect(m.stations.policy.state).toBe("active");
  });

  it("does not claim parallelism for a station that never ran", () => {
    const m = deriveFloor([ev(1, "node_started", "investigate")]);
    expect(m.parallel).toEqual([]);
  });

  it("blocks the verifier gate on a failed check and reopens it after a verified repair", () => {
    const failed = [ev(1, "node_started", "verify"), ev(2, "verification_failed", "verify", { failures: [{ rule: 2, code: "amount_mismatch" }] }),
      ev(3, "node_completed", "verify", { duration_ms: 1 })];
    expect(deriveFloor(failed).stations.verifier.state).toBe("blocked");
    expect(deriveFloor(failed).stations.verifier.notes.join(" ")).toMatch(/amount_mismatch/);
    const repaired = [...failed, ev(4, "node_started", "verify"), ev(5, "decision_verified", "verify", { route: "answer", confidence_signal: "high" }),
      ev(6, "node_completed", "verify", { duration_ms: 1 })];
    expect(deriveFloor(repaired).stations.verifier.state).toBe("done");
  });

  it("makes the human desk wait until the approval is recorded", () => {
    const req = ev(1, "approval_requested", "approval", { action: { type: "issue_credit" }, position: 1, total: 2 });
    expect(deriveFloor([req]).stations.lead.state).toBe("waiting");
    expect(deriveFloor([req, ev(2, "approval_recorded", "approval", { decision: "approve" })]).stations.lead.state).toBe("done");
  });

  it("marks the skeptic skipped only when the run says it was skipped", () => {
    expect(deriveFloor([], { skeptic_plan: "skip:ablation", variant: "multi_no_skeptic" } as any).stations.skeptic.state).toBe("skipped");
    expect(deriveFloor([], { skeptic_plan: "run:monetary", variant: "multi" } as any).stations.skeptic.state).toBe("idle");
  });

  it("shows the single-agent baseline as one desk instead of the specialist team", () => {
    const ids = visibleStations({ variant: "single" } as any).map((s) => s.id);
    expect(ids).toContain("single");
    expect(ids).not.toContain("investigator");
    expect(visibleStations({ variant: "multi" } as any).map((s) => s.id)).not.toContain("single");
  });
});

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe("FloorWorkspace (replay)", () => {
  const canvas = () => within(screen.getByTestId("floor-canvas"));

  it("starts with nothing happened, is labelled as a replay, and says it is not real time", () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" label="Maya" />);
    expect(screen.getByText(/not real time/)).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`Event 0 of ${events.length}`))).toBeInTheDocument();
    for (const b of canvas().getAllByRole("button")) expect(b).toHaveAttribute("data-state", "idle");
  });

  it("scrubbing to the end shows every station done and the parallel badge only on the two overlapping stations", () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" />);
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    const states = canvas().getAllByRole("button").map((b) => [b.getAttribute("data-station"), b.getAttribute("data-state")]);
    expect(states.every(([, s]) => s === "done")).toBe(true);
    const par = canvas().getAllByText("ran in parallel");
    expect(par).toHaveLength(2);
  });

  it("clicking a station reveals its real tool calls and receipts", async () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" />);
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    await userEvent.click(canvas().getByRole("button", { name: /Investigator/ }));
    const panel = within(screen.getByLabelText("Investigator details"));
    const calls = within(panel.getByTestId("station-toolcalls"));
    expect(calls.getByText("get_order")).toBeInTheDocument();
    expect(calls.getByText("list_payments")).toBeInTheDocument();
    expect(panel.getByText(/Ran at the same time as Policy researcher/)).toBeInTheDocument();
    expect(panel.getByText(/Time spent/)).toBeInTheDocument();
  });

  it("the skeptic panel lists the objection and its resolution", async () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" />);
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    await userEvent.click(canvas().getByRole("button", { name: /Skeptic/ }));
    const panel = within(screen.getByLabelText("Skeptic details"));
    expect(panel.getByText(/Resolved/)).toBeInTheDocument();
    expect(panel.queryByText(/ran at the same time/i)).toBeNull(); // sequential in the recording: no parallel claim
  });

  it("plays forward on a timer, pauses, and steps one event at a time", async () => {
    vi.useFakeTimers();
    render(<FloorWorkspace events={events} run={run} mode="replay" />);
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    for (let i = 0; i < 3; i++) await act(async () => { vi.advanceTimersByTime(660); }); // one tick per render cycle
    expect(screen.getByText(new RegExp(`Event 3 of ${events.length}`))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    await act(async () => { vi.advanceTimersByTime(5000); });
    expect(screen.getByText(new RegExp(`Event 3 of ${events.length}`))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Step forward one event" }));
    expect(screen.getByText(new RegExp(`Event 4 of ${events.length}`))).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Step back one event" }));
    expect(screen.getByText(new RegExp(`Event 3 of ${events.length}`))).toBeInTheDocument();
  });

  it("marks a finding on its lane only once that claim has been replayed, and marks every claim by the end", () => {
    const { container } = render(<FloorWorkspace events={events} run={run} mode="replay" />);
    const claims = events.filter((e) => e.type === "claim_added").length;
    expect(claims).toBeGreaterThan(0);
    expect(container.querySelectorAll(".mark-finding.on")).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    expect(container.querySelectorAll(".mark-finding.on")).toHaveLength(claims);
  });

  it("live mode has no replay controls and says it follows the real run", () => {
    render(<FloorWorkspace events={events} run={run} mode="live" />);
    expect(screen.queryByLabelText("Replay position")).toBeNull();
    expect(screen.getByText(/follows the real run/)).toBeInTheDocument();
  });
});

describe("public replay page", () => {
  it("labels the recording as a replay by the rule-based provider on synthetic data", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => maya })));
    render(<ReplayPage />);
    expect(await screen.findByText(/Recorded replay, not a live system/)).toBeInTheDocument();
    expect(screen.getByText(/rule-based/)).toBeInTheDocument();
    expect(screen.getByText(/synthetic/)).toBeInTheDocument();
    expect(screen.getByTestId("floor-canvas")).toBeInTheDocument();
  });

  it("fails visibly if the recording cannot be loaded", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 404 })));
    render(<ReplayPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/);
  });

  it("the bundled recording contains no approval token", () => {
    expect(JSON.stringify(maya)).not.toMatch(/tok_[A-Za-z0-9_-]{8,}/);
  });
});
