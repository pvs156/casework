import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import maya from "../public/replays/maya-run.json";
import { CaseTable } from "@/components/CaseTable";
import { FloorWorkspace } from "@/components/Floor";
import type { EventEnvelope, Run } from "@/lib/api";
import { deriveCaseRecord } from "@/lib/caseRecord";
import { buildTour } from "@/lib/tour";

const events = maya.events as unknown as EventEnvelope[];
const run = maya.run as unknown as Run;
const tour = buildTour(events);
const at = (step: number) => deriveCaseRecord(events.slice(0, tour[step].cursor), run)!;

describe("the case record is filled in only by recorded events", () => {
  it("starts with two equal payments and nothing decided about them", () => {
    const f = at(0);
    expect(f.payments.map((p) => p.amount)).toEqual(["$79.99", "$79.99"]);
    expect(f.payments.every((p) => p.finding === null)).toBe(true);
    expect(f.daysLate).toBeNull();
    expect(f.policyChecked).toBe(false);
    expect(f.challenge).toBeNull();
    expect(f.actions.map((a) => a.state)).toEqual(["blank", "blank"]);
  });

  it("labels each payment after the investigator's claim about it", () => {
    expect(at(2).payments.map((p) => p.finding)).toEqual(["settled", "hold"]);
    expect(at(2).daysLate).toBe(4);
  });

  it("opens the challenge, then answers it, on the payment that was challenged", () => {
    expect(at(3).policyChecked).toBe(true);
    expect(at(4).challenge).toMatchObject({ resolved: false, paymentId: "pay_maya_202" });
    expect(at(5).challenge?.resolved).toBe(true);
  });

  it("moves each action from checked to waiting to the lead's decision, and marks only the credit as executed", () => {
    expect(at(6).actions.map((a) => a.state)).toEqual(["checked", "checked"]);
    expect(at(7).actions.map((a) => a.state)).toEqual(["waiting", "checked"]);
    expect(at(8).actions[0]).toMatchObject({ state: "approve", executed: true });
    expect(at(9).actions[1]).toMatchObject({ state: "reject", executed: false });
  });

  it("returns nothing when the run has no order or payment receipts", () => {
    expect(deriveCaseRecord(events, { ...run, receipts: [] })).toBeNull();
  });
});

describe("CaseTable", () => {
  const lit = (c: HTMLElement) => [...c.querySelectorAll('[data-lit="true"]')].map((e) => e.getAttribute("data-lamp"));
  const words = () => within(screen.getByRole("list", { name: "What is on the table" }));
  const seek = (n: number) => fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(n) } });

  it("puts the state of the case in words, not only in the drawing", () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" tour={tour} />);
    expect(words().getAllByText(/not checked yet/)).toHaveLength(2);
    seek(tour[2].cursor);
    expect(words().getByText(/18 June.*only a hold, not a charge/)).toBeInTheDocument();
    expect(words().queryByText(/approved/)).toBeNull();
    seek(events.length);
    expect(words().getByText(/\$10\.00 store credit: approved/)).toBeInTheDocument();
    expect(words().getByText(/Message to Maya: rejected/)).toBeInTheDocument();
  });

  it("lights a lamp only while that agent is working, and both when two worked at once", () => {
    const { container } = render(<FloorWorkspace events={events} run={run} mode="replay" tour={tour} />);
    expect(lit(container)).toEqual([]);
    seek(tour[2].cursor);
    expect(lit(container).sort()).toEqual(["investigator", "policy"]);
    seek(events.length);
    expect(lit(container)).toEqual([]);
  });

  it("opens the matching walkthrough step when a lamp is chosen", async () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" tour={tour} />);
    const table = within(screen.getByRole("region", { name: "Maya's case on the table" }));
    await userEvent.click(table.getByRole("button", { name: "Skeptic" }));
    expect(screen.getByText(`Step 5 of ${tour.length}`)).toBeInTheDocument();
  });

  it("draws nothing it has no record of", () => {
    const { container } = render(<CaseTable record={at(0)} lit={[]} hand={null} onPick={() => {}} />);
    expect(container.querySelector('[data-item="credit"]')).toHaveAttribute("data-shown", "false");
  });
});

describe("walkthrough by keyboard", () => {
  it("keeps focus on a usable button when it starts, reaches the last step and closes", async () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" tour={tour} intro={<h1>Maya</h1>} />);
    screen.getByRole("button", { name: "Start the walkthrough" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(screen.getByRole("button", { name: "Next" })).toHaveFocus();
    for (let i = 1; i < tour.length; i++) await userEvent.keyboard("{Enter}");
    expect(screen.getByText(`Step ${tour.length} of ${tour.length}`)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back" })).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Close walkthrough" }));
    expect(screen.getByRole("button", { name: "Start the walkthrough" })).toHaveFocus();
  });
});
