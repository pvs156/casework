import type { EventEnvelope, Run } from "./api";
import { formatMoney, lateDays } from "./format";

/**
 * The paper form beside the walkthrough. The order, the payments and the policy wording come from the run's own
 * receipts and passages; whether a part is filled in depends only on the events that have been replayed so far.
 */
export type ActionState = "blank" | "checked" | "waiting" | "approve" | "reject" | "revise";
export interface FormPayment { id: string; date: string; amount: string; finding: "settled" | "hold" | null }
export interface FormPolicy { version: number; threshold: number; credit: string; applies: boolean; from: string; until: string | null }
export interface FormAction { type: string; amount: string | null; text: string | null; basis: string; state: ActionState; comment: string; executed: boolean }
export interface CaseFormModel {
  orderId: string; items: string; placed: string; promised: string; delivered: string;
  daysLate: number | null;
  payments: FormPayment[];
  policies: FormPolicy[]; policyChecked: boolean;
  challenge: { text: string; resolved: boolean; resolution: string; paymentId: string | null } | null;
  actions: FormAction[];
}

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** "2026-06-10T..." to "10 June", always the UTC calendar date. */
export const plainDate = (iso: string): string => `${Number(iso.slice(8, 10))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;

export function deriveCaseForm(events: EventEnvelope[], run: Run | null): CaseFormModel | null {
  const receipt = (tool: string) => run?.receipts.find((r) => r.tool === tool)?.response;
  const order = receipt("get_order"), paid = receipt("list_payments");
  if (!run || !order || !paid) return null;

  const claims = events.filter((e) => e.type === "claim_added");
  const claimed = (node: string, re: RegExp) => claims.some((e) => e.node === node && re.test(String(e.payload.text)));
  const payments: FormPayment[] = paid.payments.map((p: any) => {
    const about = claims.find((e) => String(e.payload.text).includes(p.payment_id));
    const finding = !about ? null : /pending authorization/i.test(about.payload.text) ? "hold" : "settled";
    return { id: p.payment_id, date: plainDate(p.created_at), amount: formatMoney(p.amount_cents, p.currency), finding };
  });

  const policies: FormPolicy[] = Object.values(run.passages)
    .filter((p: any) => p.category === "shipping_credit" && p.section === "2" && p.rules)
    .map((p: any) => ({
      version: p.version, threshold: p.rules.late_days_threshold, credit: formatMoney(p.rules.credit_cents, p.rules.currency),
      applies: p.applicability === "applicable", from: plainDate(p.effective_from), until: p.effective_until ? plainDate(p.effective_until) : null,
    }))
    .sort((a, b) => a.version - b.version);

  const objection = events.filter((e) => e.type === "objection_added").pop()?.payload;
  const verified = events.some((e) => e.type === "decision_verified");
  const requests = events.filter((e) => e.type === "approval_requested").map((e) => e.payload.action);
  const recorded = events.filter((e) => e.type === "approval_recorded").map((e) => e.payload);
  const actions: FormAction[] = (run.decision?.proposed_actions ?? []).map((a) => {
    const asked = requests.find((r) => r.type === a.type);
    const ruling = asked && recorded.find((r) => r.action_id === asked.action_id);
    const payload = (asked ?? a).payload as any;
    return {
      type: a.type, basis: a.basis ?? "", text: payload.text ?? null,
      amount: typeof payload.amount_cents === "number" ? formatMoney(payload.amount_cents, payload.currency) : null,
      state: ruling ? (ruling.decision as ActionState) : asked ? "waiting" : verified ? "checked" : "blank",
      comment: ruling?.comment ?? "",
      executed: events.some((e) => e.type === "action_executed" && e.payload.ok && e.payload.type === a.type),
    };
  });

  return {
    orderId: order.order_id, items: order.items.map((i: any) => i.name).join(", "),
    placed: plainDate(order.placed_at), promised: plainDate(order.promised_delivery_at), delivered: plainDate(order.delivered_at),
    daysLate: claimed("investigate", /late/i) ? lateDays(order.promised_delivery_at, order.delivered_at) : null,
    payments, policies, policyChecked: claimed("policy_research", /governs this order/i),
    challenge: objection
      ? { text: objection.text, resolved: !!objection.resolved, resolution: objection.resolution ?? "",
        paymentId: payments.find((p) => String(objection.text).includes(p.id))?.id ?? null }
      : null,
    actions,
  };
}
