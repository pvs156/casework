import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ActionReview } from "@/components/ActionReview";
import { DecisionView } from "@/components/DecisionView";
import { StatusBadge } from "@/components/StatusBadge";
import { buildEntries } from "@/components/Timeline";
import type { EventEnvelope, Run } from "@/lib/api";
import { lateDays, formatMoney, reasonText } from "@/lib/format";
import { parseSse } from "@/lib/sse";

vi.mock("next/link", () => ({ default: ({ href, children, ...p }: any) => <a href={href} {...p}>{children}</a> }));

const credit = {
  type: "issue_credit", payload: { order_id: "ord_maya_101", amount_cents: 1000, currency: "USD" },
  action_id: "act_1", payload_hash: "sha256:abcdefabcdefabcdefabcdefabcdef", approval_required: true,
  basis: "Shipping policy v1 §2", expected_record_version: 1, edited: false,
};
const message = { ...credit, type: "send_customer_message", action_id: "act_2", payload: { customer_id: "cus_maya_001", text: "Hi Maya, we proposed a credit." } };

describe("StatusBadge", () => {
  it.each([
    ["settled", "settled"], ["pending_authorization", "pending authorization"], ["reversed", "reversed"],
    ["awaiting_approval", "awaiting approval"], ["expired", "retired version"],
  ])("shows both an icon and text for %s", (status, text) => {
    const { container } = render(<StatusBadge status={status} />);
    expect(screen.getByText(new RegExp(text))).toBeInTheDocument();
    expect(container.querySelector("[aria-hidden='true']")?.textContent).toBeTruthy(); // icon present, not colour alone
  });
  it("labels a pending authorization as not a charge", () => {
    render(<StatusBadge status="pending_authorization" />);
    expect(screen.getByText(/not a charge/)).toBeInTheDocument();
  });
});

describe("ActionReview", () => {
  it("shows the exact action and lets a lead approve or reject", async () => {
    render(<ActionReview action={credit as any} position={1} total={2} role="support_lead" verified onDecide={async () => {}} />);
    expect(screen.getByText(/Review action 1 of 2: Issue store credit/)).toBeInTheDocument();
    expect(screen.getByText("$10.00")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve this exact action" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeEnabled();
  });

  it("renders no approve button when verification failed", () => {
    render(<ActionReview action={credit as any} position={1} total={1} role="support_lead" verified={false} onDecide={async () => {}} />);
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent(/Needs review/);
  });

  it("gives operators no approve/reject controls", () => {
    render(<ActionReview action={credit as any} position={1} total={1} role="support_operator" verified onDecide={async () => {}} />);
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject" })).toBeNull();
    expect(screen.getByText(/Only a support lead/)).toBeInTheDocument();
  });

  it("sends a single request when Approve is double-clicked", async () => {
    const onDecide = vi.fn(() => new Promise<void>((r) => setTimeout(r, 50)));
    render(<ActionReview action={credit as any} position={1} total={1} role="support_lead" verified onDecide={onDecide} />);
    await userEvent.dblClick(screen.getByRole("button", { name: "Approve this exact action" }));
    await waitFor(() => expect(onDecide).toHaveBeenCalledTimes(1));
    expect(onDecide).toHaveBeenCalledWith("approve", "", undefined);
    expect(screen.queryByRole("button", { name: "Approve this exact action" })).toBeNull(); // locked after submit
  });

  it("allows a retry only if the request itself failed", async () => {
    const onDecide = vi.fn().mockRejectedValueOnce(new Error("network")).mockResolvedValue(undefined);
    render(<ActionReview action={credit as any} position={1} total={1} role="support_lead" verified onDecide={onDecide} />);
    const btn = () => screen.getByRole("button", { name: "Approve this exact action" });
    await userEvent.click(btn());
    await waitFor(() => expect(btn()).toBeEnabled());
    await userEvent.click(btn());
    await waitFor(() => expect(onDecide).toHaveBeenCalledTimes(2));
  });

  it("editing a message submits a revise with the new text", async () => {
    const onDecide = vi.fn(async () => {});
    render(<ActionReview action={message as any} position={2} total={2} role="support_lead" verified onDecide={onDecide} />);
    expect(screen.getByLabelText("Exact message text")).toHaveTextContent("we proposed a credit");
    await userEvent.click(screen.getByRole("button", { name: "Edit message" }));
    const box = screen.getByRole("textbox", { name: /Edit message/ });
    await userEvent.clear(box);
    await userEvent.type(box, "New text");
    await userEvent.click(screen.getByRole("button", { name: "Submit edited version" }));
    expect(onDecide).toHaveBeenCalledWith("revise", "", { text: "New text" });
  });

  it("never describes a proposal as already done", () => {
    render(<ActionReview action={credit as any} position={1} total={1} role="support_lead" verified onDecide={async () => {}} />);
    expect(screen.getByText(/Expected effect if approved/)).toBeInTheDocument();
    expect(screen.queryByText(/refund sent|credit sent|has been issued/i)).toBeNull();
  });
});

function run(partial: Partial<Run>): Run {
  return {
    run_id: "run_1", case_id: "case_1", variant: "multi", status: "awaiting_approval", terminal_reason: null, issues: [], plan: [],
    decision: null, pending: null, objections: [], conflicts: [], skeptic_plan: "", executed: [], rejected: [], receipts: [], passages: {},
    budget: { model_calls: 4, tool_calls: 8, cost_usd: 0, input_tokens: 0, output_tokens: 0, elapsed_s: 0 }, ...partial,
  } as Run;
}

describe("DecisionView", () => {
  it("leads with the recommendation and evidence signal without a percentage", () => {
    const r = run({ decision: { route: "answer", findings: [{ claim_id: "c1", text: "Delivery was 4 days late", source_ids: ["rcpt_1"] }],
      unresolved_questions: [], proposed_actions: [credit as any], customer_draft: "Draft", confidence_signal: "high",
      approval_required: true, evidence: [], summary: "One settled charge; the second is pending.", verified: true } });
    render(<DecisionView run={r} events={[]} />);
    expect(screen.getByText(/ANSWER \+ REQUEST APPROVAL/)).toBeInTheDocument();
    expect(screen.getByText(/Evidence: HIGH/)).toBeInTheDocument();
    expect(screen.getByText(/review cue, not a probability/)).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/\d+\s?%/);
    expect(screen.getByText(/nothing has been sent/)).toBeInTheDocument();
  });

  it("shows Needs review with the exact failed rule and labels the draft unverified", () => {
    const r = run({ status: "escalated", terminal_reason: "verification_failed", decision: {
      route: "escalate", findings: [], unresolved_questions: ["failed checks"], proposed_actions: [], customer_draft: "",
      draft_unverified: "Your credit has been issued", confidence_signal: "low", approval_required: false, evidence: [],
      summary: "The proposed decision failed deterministic checks.", verified: false,
      verify_failures: [{ rule: 2, code: "amount_mismatch", detail: "credit must equal the policy amount 1000" }] } });
    render(<DecisionView run={r} events={[]} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Needs review/);
    expect(screen.getByRole("alert")).toHaveTextContent(/amount_mismatch/);
    expect(screen.getByText(/UNVERIFIED, cannot be sent/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Review actions" })).toBeNull();
  });

  it("puts the skeptic objection next to the claim it challenges", () => {
    const events = [{ run_id: "r", sequence: 1, node: "investigate", type: "claim_added", timestamp: "", trace_id: "", schema_version: "1",
      payload: { claim_id: "c9", text: "Payment pay_2 is a pending authorization.", source_ids: [] } }] as EventEnvelope[];
    const r = run({ objections: [{ objection_id: "o", claim_id: "c9", text: "Is pay_2 a second charge?", requested_evidence: [], resolved: true, resolution: "Re-read confirms hold." }],
      decision: { route: "answer", findings: [], unresolved_questions: [], proposed_actions: [], customer_draft: "", confidence_signal: "high",
        approval_required: false, evidence: [], summary: "s", verified: true } });
    render(<DecisionView run={r} events={events} />);
    expect(screen.getByText(/Challenged claim: Payment pay_2 is a pending authorization/)).toBeInTheDocument();
    expect(screen.getByText(/Resolved/)).toBeInTheDocument();
  });
});

describe("timeline + sse + format helpers", () => {
  const ev = (sequence: number, type: string, node: string, payload: any): EventEnvelope =>
    ({ run_id: "r", sequence, node, type, timestamp: "", trace_id: "", schema_version: "1", payload });

  it("pairs tool requests with returns and explains why each tool was used", () => {
    const entries = buildEntries([
      ev(1, "tool_requested", "investigate", { tool: "get_order", why: "Confirm what was ordered." }),
      ev(2, "tool_returned", "investigate", { tool: "get_order", attempt: 0, error: null, receipt_id: "rcpt_1", duration_ms: 4 }),
    ]);
    expect(entries).toHaveLength(1);
    expect(entries[0].detail).toBe("Confirm what was ordered.");
    expect(entries[0].chips).toContain("rcpt_1");
  });

  it("shows a failed attempt and retry visibly", () => {
    const entries = buildEntries([ev(1, "tool_returned", "investigate", { tool: "get_order", attempt: 0, error: "timeout", receipt_id: null, duration_ms: 2 })]);
    expect(entries[0].title).toMatch(/failed: timeout, retrying/);
  });

  it("parses SSE blocks, ignores keep-alives and returns the partial remainder", () => {
    const { events, rest } = parseSse(": keep-alive\n\nid: 3\nevent: claim_added\ndata: {\"a\":1}\n\nid: 4\nevent: par");
    expect(events).toEqual([{ id: "3", event: "claim_added", data: "{\"a\":1}" }]);
    expect(rest).toBe("id: 4\nevent: par");
  });

  it("formats money from integer cents and counts late days by calendar date", () => {
    expect(formatMoney(7999, "USD")).toBe("$79.99");
    expect(lateDays("2026-06-15T23:59:00Z", "2026-06-19T15:30:00Z")).toBe(4);
    expect(reasonText("budget_exhausted:tool_calls")).toMatch(/run limit/);
    expect(reasonText("approval_expired")).toMatch(/Nothing was executed/);
  });
});
