import type { ReactNode } from "react";

/** Every status carries an icon AND text; colour is never the only signal. */
const STATUS: Record<string, { icon: string; label: string; tone: string }> = {
  settled: { icon: "✓", label: "settled", tone: "ok" },
  pending_authorization: { icon: "⏳", label: "pending authorization (not a charge)", tone: "warn" },
  reversed: { icon: "↩", label: "reversed", tone: "muted" },
  refunded: { icon: "↺", label: "refunded", tone: "muted" },
  failed: { icon: "✕", label: "failed", tone: "bad" },
  // case / run states
  new: { icon: "○", label: "ready to investigate", tone: "muted" },
  investigating: { icon: "●", label: "investigating", tone: "info" },
  awaiting_approval: { icon: "⏸", label: "awaiting approval", tone: "warn" },
  completed: { icon: "✓", label: "completed", tone: "ok" },
  escalated: { icon: "▲", label: "escalated", tone: "bad" },
  needs_clarification: { icon: "?", label: "needs clarification", tone: "warn" },
  // policy applicability
  applicable: { icon: "✓", label: "applies", tone: "ok" },
  expired: { icon: "✕", label: "retired version, does not apply", tone: "muted" },
  future: { icon: "◷", label: "future version, does not apply", tone: "muted" },
};

export function statusLabel(status: string): string {
  return STATUS[status]?.label ?? status.replace(/_/g, " ");
}

export function StatusBadge({ status, children }: { status: string; children?: ReactNode }) {
  const s = STATUS[status] ?? { icon: "•", label: status.replace(/_/g, " "), tone: "muted" };
  return (
    <span className={`badge badge-${s.tone}`} data-status={status}>
      <span aria-hidden="true">{s.icon}</span> {children ?? s.label}
    </span>
  );
}
