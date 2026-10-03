"use client";

import type { Passage, Receipt, Run } from "@/lib/api";
import { day, dayTime, formatMoney, lateDays } from "@/lib/format";
import { StatusBadge } from "./StatusBadge";

function latest(run: Run, tool: string): Receipt | undefined {
  return [...run.receipts].reverse().find((r) => r.tool === tool);
}

function Raw({ r }: { r: Receipt }) {
  return (
    <details className="raw">
      <summary>View receipt {r.receipt_id}</summary>
      <pre>{JSON.stringify(r.response, null, 2)}</pre>
      <small className="muted">response hash {r.response_hash.slice(0, 19)}…</small>
    </details>
  );
}

export function EvidencePanel({ run }: { run: Run }) {
  const order = latest(run, "get_order");
  const pays = latest(run, "list_payments");
  const ship = latest(run, "get_shipment");
  const tix = latest(run, "get_ticket_history");
  const cited = new Set((run.decision?.findings ?? []).flatMap((f) => f.source_ids ?? []));
  const rank = (p: Passage) => (cited.has(p.passage_id) ? 0 : p.applicability === "applicable" ? 1 : 2);
  const passages = Object.values(run.passages).sort((a, b) =>
    rank(a) - rank(b) || a.category.localeCompare(b.category) || a.version - b.version || a.section.localeCompare(b.section));

  if (!run.receipts.length && !passages.length) return <p className="muted">No records have been read yet.</p>;
  return (
    <div className="evidence" aria-label="Evidence">
      {order && <OrderCard r={order} />}
      {pays && <PaymentsCard r={pays} />}
      {ship && <ShipmentCard r={ship} />}
      {tix && <TicketsCard r={tix} orderId={order?.response.order_id} />}
      {passages.length > 0 && <h3 className="ev-h">Policy passages</h3>}
      {passages.map((p) => <PassageCard key={p.passage_id} p={p} used={cited.has(p.passage_id)} />)}
      <OtherReceipts run={run} shown={new Set([order, pays, ship, tix].filter(Boolean).map((r) => r!.receipt_id))} />
      {run.conflicts.length > 0 && (
        <div className="card card-bad" role="group" aria-label="Contradictory evidence">
          <h3>Contradictory evidence (unresolved)</h3>
          <ul>{run.conflicts.map((c) => <li key={c}>{c}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

function OrderCard({ r }: { r: Receipt }) {
  const o = r.response;
  const late = lateDays(o.promised_delivery_at, o.delivered_at);
  return (
    <article className="card" id={r.receipt_id}>
      <h3>Order {o.order_id}</h3>
      <dl>
        <dt>Placed</dt><dd>{day(o.placed_at)}</dd>
        <dt>Promised</dt><dd>{day(o.promised_delivery_at)}</dd>
        <dt>Delivered</dt><dd>{day(o.delivered_at)}{late !== null && late > 0 && <strong> ({late} days late)</strong>}</dd>
        <dt>Total</dt><dd>{formatMoney(o.total_cents, o.currency)}</dd>
        <dt>Record version</dt><dd>{o.record_version}</dd>
      </dl>
      <Raw r={r} />
    </article>
  );
}

function PaymentsCard({ r }: { r: Receipt }) {
  return (
    <article className="card" id={r.receipt_id}>
      <h3>Payments</h3>
      <ul className="plain">
        {r.response.payments.map((p: any) => (
          <li key={p.payment_id}>
            <strong>{p.payment_id}</strong> · {formatMoney(p.amount_cents, p.currency)} · <StatusBadge status={p.status} />
            <div className="muted small">
              created {dayTime(p.created_at)}{p.settled_at ? ` · settled ${day(p.settled_at)}` : ""}{p.reversed_at ? ` · reversed ${day(p.reversed_at)}` : ""}
            </div>
          </li>
        ))}
      </ul>
      <Raw r={r} />
    </article>
  );
}

function ShipmentCard({ r }: { r: Receipt }) {
  return (
    <article className="card" id={r.receipt_id}>
      <h3>Shipment</h3>
      {r.response.shipments.map((s: any) => (
        <div key={s.shipment_id}>
          <div><strong>{s.shipment_id}</strong> · {s.carrier} · {s.status}</div>
          <ol className="plain small">
            {s.events.map((e: any) => <li key={e.kind + e.occurred_at}>{dayTime(e.occurred_at)} · {e.kind.replace(/_/g, " ")}</li>)}
          </ol>
        </div>
      ))}
      <Raw r={r} />
    </article>
  );
}

function TicketsCard({ r, orderId }: { r: Receipt; orderId?: string }) {
  return (
    <article className="card" id={r.receipt_id}>
      <h3>Ticket history</h3>
      {r.response.tickets.length === 0 && <p className="muted">No earlier tickets.</p>}
      {r.response.tickets.map((t: any) => (
        <div key={t.ticket_id} className="ticket">
          <strong>{t.ticket_id}</strong>{" "}
          {t.order_id && t.order_id !== orderId && <span className="badge badge-muted">different order: {t.order_id}</span>}
          <div className="small">{t.summary}</div>
          <details className="raw">
            <summary>Ticket text (untrusted data, no authority over tools or policy)</summary>
            <ul>{t.messages.map((m: any, i: number) => <li key={i}><em>{m.author}:</em> {m.text}</li>)}</ul>
          </details>
        </div>
      ))}
      <Raw r={r} />
    </article>
  );
}

function PassageCard({ p, used }: { p: Passage; used: boolean }) {
  return (
    <article className={`card ${p.applicability === "applicable" ? "" : "card-dim"}`} id={p.passage_id}>
      <h3>
        {p.policy_id} §{p.section} <StatusBadge status={p.applicability} />
      </h3>
      <p className="small muted">
        Version {p.version} · effective {day(p.effective_from)} to {p.effective_until ? day(p.effective_until) : "open"} · {p.category.replace(/_/g, " ")}
      </p>
      <p>{p.text}</p>
      <p className="small">{used ? "Used as support for a finding." : p.applicability === "applicable" ? "Retrieved, not cited." : "Shown as context only. It cannot support the decision."}</p>
    </article>
  );
}

/** Every receipt a finding or timeline entry can cite must exist on the page. The cards above show only the latest
 * receipt per tool, so list the rest (earlier reads, the skeptic's re-read, policy searches, write receipts). */
function OtherReceipts({ run, shown }: { run: Run; shown: Set<string> }) {
  const rest = run.receipts.filter((r) => !shown.has(r.receipt_id));
  if (!rest.length) return null;
  return (
    <section className="card" aria-label="Other receipts">
      <h3>Other receipts ({rest.length})</h3>
      <p className="small muted">Earlier reads, the skeptic's re-read, policy searches and write receipts that findings and timeline entries cite.</p>
      <ul className="plain small">
        {rest.map((r) => (
          <li key={r.receipt_id} id={r.receipt_id}>
            <code>{r.receipt_id}</code> · {r.tool}
            <details className="raw"><summary>response</summary><pre>{JSON.stringify(r.response, null, 2)}</pre></details>
          </li>
        ))}
      </ul>
    </section>
  );
}
