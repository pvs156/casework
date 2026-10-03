export function formatMoney(cents: number, currency = "USD"): string {
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(cents / 100);
  } catch {
    return `${currency} ${(cents / 100).toFixed(2)}`;
  }
}

/** Dates are shown as UTC calendar dates (YYYY-MM-DD) so labels never shift with the viewer's timezone. */
export const day = (iso?: string | null): string => (iso ? iso.slice(0, 10) : "-");
export const dayTime = (iso?: string | null): string => (iso ? iso.replace("T", " ").replace("Z", " UTC").slice(0, 20) : "-");

export function lateDays(promised?: string | null, delivered?: string | null): number | null {
  if (!promised || !delivered) return null;
  const a = Date.UTC(+promised.slice(0, 4), +promised.slice(5, 7) - 1, +promised.slice(8, 10));
  const b = Date.UTC(+delivered.slice(0, 4), +delivered.slice(5, 7) - 1, +delivered.slice(8, 10));
  return Math.round((b - a) / 86_400_000);
}

export const NODE_LABEL: Record<string, string> = {
  intake: "Intake", triage: "Triage", investigate: "Investigator", policy_research: "Policy researcher",
  reconcile: "Reconcile", skeptic: "Skeptic", resolve: "Resolution", single_agent: "Single agent",
  verify: "Verifier", approval: "Approval", execute: "Execute", complete: "Complete", system: "System",
};

export const ACTION_LABEL: Record<string, string> = {
  issue_credit: "Issue store credit", issue_refund: "Issue refund", send_customer_message: "Send customer message",
  create_ticket_note: "Add ticket note",
};

export const REASON_TEXT: Record<string, string> = {
  tool_failure: "A required record could not be read, so the case was escalated instead of guessing.",
  schema_failure: "The model returned an unusable answer, so the case was escalated.",
  provider_unavailable: "The model service was unavailable, so the case was escalated with the evidence gathered so far.",
  verification_failed: "The proposed decision failed deterministic checks and was not allowed through.",
  precondition_changed: "A record changed after review. Nothing was executed; the action needs a fresh review.",
  approval_expired: "The approval expired before it could be used. Nothing was executed; renewed review is needed.",
  approval_hash_mismatch: "The approval did not match the exact action. Nothing was executed.",
  approval_missing: "No valid approval was available. Nothing was executed.",
  order_not_found: "That order could not be found for this customer.",
  missing_order: "An order ID is needed before any records can be checked.",
};

export function reasonText(reason?: string | null): string {
  if (!reason) return "";
  if (reason.startsWith("budget_exhausted")) {
    return `A run limit was reached (${reason.split(":")[1] ?? "budget"}). Evidence gathered so far is preserved and the case was escalated.`;
  }
  if (reason.startsWith("system_error")) return `An unexpected system error stopped the run. Reference: ${reason.split(":")[1] ?? "unknown"}. No action was taken.`;
  return REASON_TEXT[reason] ?? reason.replace(/_/g, " ");
}
