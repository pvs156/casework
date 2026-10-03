import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import maya from "../public/replays/maya-run.json";
import ReplayPage from "@/app/replay/page";
import type { EventEnvelope, Run } from "@/lib/api";
import { deriveFloor } from "@/lib/floor";
import { buildTour } from "@/lib/tour";

vi.mock("next/link", () => ({ default: ({ href, children, ...p }: any) => <a href={href} {...p}>{children}</a> }));
afterEach(() => vi.unstubAllGlobals());

const events = maya.events as unknown as EventEnvelope[];
const run = maya.run as unknown as Run;
const tour = buildTour(events);

describe("guided tour of the recorded Maya run", () => {
  it("finds every step in the real recording, in order", () => {
    expect(tour.map((s) => s.title)).toEqual([
      "The customer's claim", "Triage splits the request", "The investigator finds a pending authorization",
      "The policy researcher checks which rule applies", "The skeptic challenges the 'double charge'",
      "The challenge is resolved by evidence", "The verifier checks the proposal in code",
      "The lead reviews the exact action", "The credit is approved and executed (simulated)", "The message is rejected",
    ]);
    const cursors = tour.map((s) => s.cursor);
    expect(cursors).toEqual([...cursors].sort((a, b) => a - b));
    expect(cursors[cursors.length - 1]).toBeLessThanOrEqual(events.length);
  });

  it("each step shows what its caption says at that point in the run", () => {
    const at = (i: number) => deriveFloor(events.slice(0, tour[i].cursor), run);
    expect(at(2).stations.investigator.claims.some((c) => /pending authorization/i.test(c.text))).toBe(true);
    expect(at(2).stations.skeptic.state).toBe("idle"); // the skeptic has not spoken yet
    expect(at(3).stations.policy.claims.some((c) => /governs this order/i.test(c.text))).toBe(true);
    expect(at(4).stations.skeptic.objections.some((o) => !o.resolved)).toBe(true);
    expect(at(5).stations.skeptic.objections.every((o) => o.resolved)).toBe(true);
    expect(at(6).stations.verifier.notes.join(" ")).toMatch(/Passed/);
    expect(at(7).stations.lead.state).toBe("waiting"); // nothing has been approved yet
    expect(at(7).stations.execute.toolCalls.some((t) => t.tool === "issue_credit")).toBe(false);
    expect(at(8).stations.execute.notes.join(" ")).toMatch(/Executed issue credit \(simulated\)/);
    expect(at(9).stations.lead.notes.join(" ")).toMatch(/reject/);
  });

  it("omits a step whose event is not in the recording instead of inventing it", () => {
    const t = buildTour(events.filter((e) => e.node !== "skeptic"));
    expect(t.some((s) => /skeptic/i.test(s.title))).toBe(false);
    expect(t.length).toBe(tour.length - 2);
  });

  it("keeps 'simulated' and 'fictional' visible in the story", () => {
    const all = tour.map((s) => s.text).join(" ");
    expect(all).toMatch(/fictional/i);
    expect(all).toMatch(/simulated/i);
  });

  it("steps through the replay page: Start, Next, Back, Close", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => maya })));
    render(<ReplayPage />);
    await screen.findByText(/Recorded replay, not a live system/);
    await userEvent.click(screen.getByRole("button", { name: "Start the walkthrough" }));
    const card = within(screen.getByLabelText("Guided walkthrough"));
    expect(card.getByText(`Step 1 of ${tour.length}`)).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Next" }));
    await userEvent.click(card.getByRole("button", { name: "Next" }));
    expect(card.getByText("The investigator finds a pending authorization")).toBeInTheDocument();
    // the floor moved with the story: the replay is at that step's event and the investigator's panel is open
    expect(screen.getByText(new RegExp(`Event ${tour[2].cursor} of ${events.length}`))).toBeInTheDocument();
    expect(screen.getByLabelText("Investigator details")).toBeInTheDocument();
    await userEvent.click(card.getByRole("button", { name: "Back" }));
    expect(card.getByText("Triage splits the request")).toBeInTheDocument();
    fireEvent.click(card.getByRole("button", { name: "Close walkthrough" }));
    expect(screen.getByRole("button", { name: "Start the walkthrough" })).toBeInTheDocument();
  });
});
