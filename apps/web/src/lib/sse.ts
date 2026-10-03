import { API, authHeaders, type EventEnvelope } from "./api";

/** Parse a text/event-stream chunk buffer into complete events; returns the unconsumed remainder. */
export function parseSse(buffer: string): { events: { id?: string; event: string; data: string }[]; rest: string } {
  const parts = buffer.split("\n\n");
  const rest = parts.pop() ?? "";
  const events = [];
  for (const block of parts) {
    let id: string | undefined;
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // keep-alive comment
      if (line.startsWith("id:")) id = line.slice(3).trim();
      else if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trim());
    }
    if (data.length || event === "end") events.push({ id, event, data: data.join("\n") });
  }
  return { events, rest };
}

/**
 * Stream run events with fetch so the Authorization header can be sent (EventSource cannot, and tokens must not
 * go in URLs). Resumes from `lastId` via the Last-Event-ID header. Resolves with "ended" when the server closes
 * the stream after a terminal run; throws on network loss so the caller can reconnect.
 */
export async function streamEvents(
  caseId: string, runId: string, lastId: number, onEvent: (e: EventEnvelope) => void, signal: AbortSignal,
): Promise<"ended"> {
  const res = await fetch(`${API}/api/cases/${caseId}/runs/${runId}/events`, {
    headers: { ...authHeaders(), Accept: "text/event-stream", ...(lastId ? { "Last-Event-ID": String(lastId) } : {}) },
    signal,
  });
  if (!res.ok || !res.body) throw new Error(`event stream failed (${res.status})`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) throw new Error("event stream closed");
    buf += decoder.decode(value, { stream: true });
    const { events, rest } = parseSse(buf);
    buf = rest;
    for (const ev of events) {
      if (ev.event === "end") return "ended";
      if (ev.data) onEvent(JSON.parse(ev.data) as EventEnvelope);
    }
  }
}
