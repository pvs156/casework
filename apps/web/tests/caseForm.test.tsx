import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import maya from "../public/replays/maya-run.json";
import { CaseForm } from "@/components/CaseForm";
import { FloorWorkspace } from "@/components/Floor";
import type { EventEnvelope, Run } from "@/lib/api";
import { deriveCaseForm } from "@/lib/caseForm";
import { buildTour } from "@/lib/tour";

const events = maya.events as unknown as EventEnvelope[];
const run = maya.run as unknown as Run;
const tour = buildTour(events);
const at = (step: number) => deriveCaseForm(events.slice(0, tour[step].cursor), run)!;

describe("the case form is filled in only by recorded events", () => {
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
    expect(deriveCaseForm(events, { ...run, receipts: [] })).toBeNull();
  });
});

describe("CaseForm", () => {
  it("says in words that an unread part is blank and that a hold is not a charge", () => {
    const { rerender } = render(<CaseForm form={at(0)} />);
    expect(screen.getAllByText("Not checked yet")).not.toHaveLength(0);
    rerender(<CaseForm form={at(2)} />);
    expect(screen.getByText("A hold, not a charge")).toBeInTheDocument();
  });

  it("follows the walkthrough", () => {
    render(<FloorWorkspace events={events} run={run} mode="replay" tour={tour} />);
    const form = within(screen.getByRole("region", { name: "Maya's case form" }));
    expect(form.queryByText("Approved")).toBeNull();
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    expect(form.getByText("Approved")).toBeInTheDocument();
    expect(form.getByText("Rejected")).toBeInTheDocument();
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
