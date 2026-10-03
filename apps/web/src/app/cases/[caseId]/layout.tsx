"use client";

import Link from "next/link";
import { useParams, usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { ProgressRail } from "@/components/Timeline";
import { StateBanner } from "@/components/StateBanner";
import { StatusBadge, statusLabel } from "@/components/StatusBadge";
import { CaseProvider, useCase } from "@/lib/CaseContext";

const TABS = [
  { slug: "investigation", label: "Investigation" },
  { slug: "floor", label: "Floor" },
  { slug: "decision", label: "Decision" },
  { slug: "approval", label: "Approval and audit" },
];

function Shell({ children }: { children: ReactNode }) {
  const { detail, run, events, error, streamLost, loading, startRun } = useCase();
  const path = usePathname();
  const [busy, setBusy] = useState(false);
  const [announce, setAnnounce] = useState("");
  const status = run?.status ?? detail?.status ?? "new";
  const active = status === "investigating" || status === "awaiting_approval";

  // one polite announcement per status change, never one per event
  useEffect(() => { setAnnounce(`Case status: ${statusLabel(status)}`); }, [status]);

  if (loading) return <p className="muted">Loading case…</p>;
  return (
    <>
      <div className="case-head">
        <div>
          <p className="small muted"><Link href="/">Inbox</Link> / {detail?.case_id}</p>
          <h1>{detail?.customer_name ?? "Case"} <StatusBadge status={status} /></h1>
          <p className="muted">{detail?.case_text}</p>
          {run?.issues.length ? <p className="small">Issues: {run.issues.map((i) => i.replace(/_/g, " ")).join(" + ")} · run variant {run.variant}</p> : null}
        </div>
        <button
          className="btn btn-primary"
          disabled={busy || active}
          onClick={async () => { setBusy(true); try { await startRun(); } finally { setBusy(false); } }}
        >
          {run ? (status === "awaiting_approval" ? "Awaiting approval" : active ? "Investigation running" : "Re-run investigation") : "Run investigation"}
        </button>
      </div>
      <div role="status" aria-live="polite" className="sr-only">{announce}</div>
      <StateBanner run={run} detail={detail} error={error} streamLost={streamLost} />
      {run && <ProgressRail events={events} run={run} />}
      <nav className="tabs" aria-label="Case views">
        {TABS.map((t) => (
          <Link key={t.slug} href={`/cases/${detail?.case_id}/${t.slug}`} className={path.endsWith(t.slug) ? "tab on" : "tab"} aria-current={path.endsWith(t.slug) ? "page" : undefined}>
            {t.label}
          </Link>
        ))}
      </nav>
      {children}
    </>
  );
}

export default function CaseLayout({ children }: { children: ReactNode }) {
  const { caseId } = useParams<{ caseId: string }>();
  return <CaseProvider caseId={caseId}><Shell>{children}</Shell></CaseProvider>;
}
