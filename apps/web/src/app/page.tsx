"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { StatusBadge } from "@/components/StatusBadge";
import { api, ApiError, type CaseSummary, type CustomerOpt } from "@/lib/api";
import { day, formatMoney } from "@/lib/format";
import { useSession } from "@/lib/session";

const FILTERS = [
  { key: "all", label: "All cases", test: () => true },
  { key: "approval", label: "Awaiting approval", test: (c: CaseSummary) => c.status === "awaiting_approval" },
  { key: "attention", label: "Needs attention", test: (c: CaseSummary) => ["needs_clarification", "escalated", "failed"].includes(c.status) },
  { key: "done", label: "Completed", test: (c: CaseSummary) => c.status === "completed" },
];

export default function Inbox() {
  const router = useRouter();
  const { session } = useSession();
  const [cases, setCases] = useState<CaseSummary[] | null>(null);
  const [customers, setCustomers] = useState<CustomerOpt[]>([]);
  const [filter, setFilter] = useState("all");
  const [customerId, setCustomerId] = useState("");
  const [orderId, setOrderId] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [c, cu] = await Promise.all([api.cases(), api.customers()]);
      setCases(c.cases);
      setCustomers(cu.customers);
      setCustomerId((cur) => cur || cu.customers[0]?.customer_id || "");
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load the inbox.");
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(() => void load(), 4000);
    return () => clearInterval(t);
  }, [load]);

  const orders = useMemo(() => customers.find((c) => c.customer_id === customerId)?.orders ?? [], [customers, customerId]);
  const shown = (cases ?? []).filter(FILTERS.find((f) => f.key === filter)!.test);

  async function investigate(e: React.FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const c = await api.createCase({ customer_id: customerId, order_id: orderId || null, case_text: text });
      await api.startRun(c.case_id);
      router.push(`/cases/${c.case_id}/investigation`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not start the investigation.");
      setBusy(false);
    }
  }

  return (
    <div className="inbox">
      <nav className="side" aria-label="Inbox filters">
        <h2>Inbox</h2>
        <ul className="plain">
          {FILTERS.map((f) => (
            <li key={f.key}>
              <button type="button" className={`link-btn ${filter === f.key ? "on" : ""}`} aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}>
                {f.label} {cases && <span className="muted">({cases.filter(f.test).length})</span>}
              </button>
            </li>
          ))}
        </ul>
        <p className="small muted">Signed in as {session?.role === "support_lead" ? "support lead" : "operator"} (demo).</p>
      </nav>

      <div>
        <form className="card" onSubmit={investigate} aria-labelledby="new-case">
          <h2 id="new-case">New case</h2>
          <p className="small muted">All customers, orders and payments here are fictional.</p>
          <div className="row">
            <label className="field">Customer
              <select value={customerId} onChange={(e) => { setCustomerId(e.target.value); setOrderId(""); }}>
                {customers.map((c) => <option key={c.customer_id} value={c.customer_id}>{c.display_name}</option>)}
              </select>
            </label>
            <label className="field">Order (optional)
              <select value={orderId} onChange={(e) => setOrderId(e.target.value)}>
                <option value="">No order selected</option>
                {orders.map((o) => <option key={o.order_id} value={o.order_id}>{o.order_id} · {day(o.placed_at)} · {formatMoney(o.total_cents, o.currency)}</option>)}
              </select>
            </label>
          </div>
          {!orderId && <p className="small muted">No order selected: the agents search only within this customer's records and ask before guessing.</p>}
          <label className="field">Complaint
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} minLength={3} maxLength={2000} required
              placeholder="My package was late and I was charged twice…" />
          </label>
          <button className="btn btn-primary" disabled={busy || !customerId || text.trim().length < 3}>
            {busy ? "Starting…" : "Investigate case"}
          </button>
        </form>

        {error && <p className="banner banner-bad" role="alert">{error}</p>}

        <section className="card" aria-labelledby="cases-h">
          <h2 id="cases-h">Cases</h2>
          {cases === null && !error && <p className="muted">Loading cases…</p>}
          {cases && shown.length === 0 && (
            <p className="muted">{cases.length === 0 ? "The inbox is empty. Create a case above, or run `python -m casework.cli seed-demo` to load the seeded demo cases." : "No cases match this filter."}</p>
          )}
          {shown.length > 0 && (
            <div className="table-wrap">
              <table>
                <thead><tr><th>Case</th><th>Status</th><th>Customer</th><th>Issues</th><th>Updated</th><th /></tr></thead>
                <tbody>
                  {shown.map((c) => (
                    <tr key={c.case_id}>
                      <td><Link href={`/cases/${c.case_id}/${c.status === "awaiting_approval" ? "approval" : "investigation"}`}>{c.case_id}</Link>
                        <div className="small muted clip">{c.case_text}</div></td>
                      <td><StatusBadge status={c.status} /></td>
                      <td>{c.customer_name}</td>
                      <td>{c.issues.length ? c.issues.map((i) => i.replace(/_/g, " ")).join(", ") : "-"}</td>
                      <td>{day(c.updated_at)}</td>
                      <td>
                        <Link className="btn" href={`/cases/${c.case_id}/investigation`}>
                          {c.status === "new" ? "Run investigation" : "Open"}
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
