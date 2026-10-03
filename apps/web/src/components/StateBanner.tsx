"use client";

import type { ApiError, CaseDetail, Run } from "@/lib/api";
import { reasonText } from "@/lib/format";

/** One place for the required interface states: clarification, denied, unavailable, stream lost, rejected, expired, failed. */
export function StateBanner({ run, detail, error, streamLost }: {
  run: Run | null; detail: CaseDetail | null; error: ApiError | null; streamLost: boolean;
}) {
  const out: { tone: string; text: string; role?: string }[] = [];
  if (error?.status === 403) out.push({ tone: "bad", text: "You do not have access to this case. Scoped access hides records that belong to other operators or customers.", role: "alert" });
  else if (error?.status === 404) out.push({ tone: "bad", text: "This case or run could not be found.", role: "alert" });
  else if (error) out.push({ tone: "bad", text: error.message, role: "alert" });
  if (streamLost && run && !["completed", "escalated", "failed", "needs_clarification"].includes(run.status)) {
    out.push({ tone: "warn", text: "Live updates were interrupted. Showing the last saved events and reconnecting…", role: "status" });
  }
  if (!detail?.latest_run && detail) {
    out.push({ tone: "info", text: detail.order_id
      ? "Ready. Press “Run investigation” to start."
      : "No order ID was given. The agents will only look inside this customer's records, and will ask for an order ID before any lookup." });
  }
  if (run?.status === "needs_clarification") {
    out.push({ tone: "warn", text: `Clarification needed: ${run.decision?.unresolved_questions?.[0] ?? reasonText(run.terminal_reason)} Work completed so far is preserved; no records were guessed.` });
  }
  if (run?.status === "escalated") {
    const unavailable = run.terminal_reason === "tool_failure";
    out.push({ tone: "bad", text: `${unavailable ? "Source unavailable. " : ""}${reasonText(run.terminal_reason)}`, role: "alert" });
  }
  if (run?.status === "failed") out.push({ tone: "bad", text: reasonText(run.terminal_reason) || "The run failed safely. No action was taken.", role: "alert" });
  if (run?.rejected?.length && !run.executed.length && run.status === "completed") {
    out.push({ tone: "info", text: `Rejected: ${run.rejected.map((r) => `${r.type.replace(/_/g, " ")}${r.comment ? ` (“${r.comment}”)` : ""}`).join(", ")}. No action was executed.` });
  }
  return (
    <div>
      {out.map((b, i) => <p key={i} className={`banner banner-${b.tone}`} role={b.role}>{b.text}</p>)}
    </div>
  );
}
