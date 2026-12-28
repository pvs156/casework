import type { Decision, Objection, ProposedAction } from "@/generated/types";

/** Public demo build: only the recorded replay is served, so no request may go to an API. */
export const REPLAY_ONLY = process.env.NEXT_PUBLIC_REPLAY_ONLY === "1";
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export type Role = "support_operator" | "support_lead";
export type CaseStatus =
  | "new" | "investigating" | "awaiting_approval" | "completed" | "escalated" | "failed" | "needs_clarification";

export interface Session { token: string; role: Role; operator_id: string }

export interface CaseSummary {
  case_id: string; customer_id: string; customer_name: string; order_id: string | null; case_text: string;
  status: CaseStatus; created_at: string; updated_at: string; issues: string[]; latest_run_id: string | null;
}
export interface Receipt {
  receipt_id: string; tool: string; request: Record<string, unknown>; response: any; response_hash: string; created_at: string;
}
export interface Passage {
  passage_id: string; policy_id: string; version: number; category: string; section: string;
  effective_from: string; effective_until: string | null; text: string;
  applicability: "applicable" | "expired" | "future"; rules: Record<string, unknown>;
}
export interface VerifyFailure { rule: number; code: string; detail: string }
export interface RunDecision extends Decision { verify_failures?: VerifyFailure[]; draft_unverified?: string }
export interface Pending { action: ProposedAction; position: number; total: number }
export interface ExecutedEntry {
  action_id: string; type: string; ok: boolean; receipt_id?: string; error?: string; message?: string;
  result?: Record<string, unknown>;
}
export interface RejectedEntry { action_id: string; type: string; comment: string; approval_id?: string }
export interface Run {
  run_id: string; case_id: string; variant: string; status: CaseStatus; terminal_reason: string | null;
  issues: string[]; plan: { step: string; why: string }[]; decision: RunDecision | null; pending: Pending | null;
  objections: Objection[]; conflicts: string[]; skeptic_plan: string; executed: ExecutedEntry[]; rejected: RejectedEntry[];
  receipts: Receipt[]; passages: Record<string, Passage>;
  budget: { model_calls: number; tool_calls: number; cost_usd: number; input_tokens: number; output_tokens: number; elapsed_s: number };
}
export interface CaseDetail extends CaseSummary { runs: { run_id: string; status: CaseStatus; variant: string }[]; latest_run: Run | null }
export interface CustomerOpt {
  customer_id: string; display_name: string;
  orders: { order_id: string; placed_at: string; total_cents: number; currency: string; status: string }[];
}
export interface EventEnvelope {
  run_id: string; sequence: number; node: string; type: string; timestamp: string; trace_id: string;
  schema_version: string; payload: Record<string, any>;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

const KEY = "casework.session";

export function getSession(): Session | null {
  try {
    const raw = typeof window === "undefined" ? null : window.sessionStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}
export function setSession(s: Session | null): void {
  try {
    if (s) window.sessionStorage.setItem(KEY, JSON.stringify(s));
    else window.sessionStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: session lives in memory only */
  }
}

export function authHeaders(): Record<string, string> {
  const s = getSession();
  return s ? { Authorization: `Bearer ${s.token}` } : {};
}

let reauth: (() => Promise<boolean>) | null = null;
/** The session provider registers a re-login so a stale demo token (e.g. after the demo DB was re-seeded) self-heals. */
export function setReauth(fn: (() => Promise<boolean>) | null): void {
  reauth = fn;
}

/**
 * fetch with the session header. On a 401 it re-logs in once and retries with the fresh token, so JSON calls, the
 * trace download and the event stream all recover from an expired demo session the same way.
 */
export async function authedFetch(url: string, init: RequestInit = {}, retried = false): Promise<Response> {
  const res = await fetch(url, { ...init, headers: { ...authHeaders(), ...(init.headers ?? {}) } });
  if (res.status === 401 && !retried && reauth && !url.endsWith("/api/demo/login") && (await reauth())) {
    return authedFetch(url, init, true);
  }
  return res;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await authedFetch(`${API}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init.headers ?? {}) },
  });
  if (!res.ok) {
    let body: any = {};
    try {
      body = await res.json();
    } catch {
      /* non-JSON error */
    }
    throw new ApiError(res.status, body.code ?? "error", body.message ?? res.statusText);
  }
  return (await res.json()) as T;
}

export const api = {
  login: (role: Role) =>
    request<Session>("/api/demo/login", { method: "POST", body: JSON.stringify({ role }), headers: { Authorization: "" } }),
  customers: () => request<{ customers: CustomerOpt[] }>("/api/customers"),
  cases: () => request<{ cases: CaseSummary[] }>("/api/cases"),
  createCase: (body: { customer_id: string; order_id?: string | null; case_text: string }) =>
    request<{ case_id: string }>("/api/cases", {
      method: "POST", body: JSON.stringify(body), headers: { "Idempotency-Key": crypto.randomUUID() },
    }),
  getCase: (id: string) => request<CaseDetail>(`/api/cases/${id}`),
  startRun: (caseId: string, variant?: string) =>
    request<{ run_id: string }>(`/api/cases/${caseId}/runs`, { method: "POST", body: JSON.stringify({ variant: variant ?? null }) }),
  getRun: (caseId: string, runId: string) => request<Run>(`/api/cases/${caseId}/runs/${runId}`),
  decide: (caseId: string, runId: string, body: {
    action_id: string; decision: "approve" | "reject" | "revise"; payload_hash: string; comment?: string; payload?: Record<string, unknown>;
  }) => request<{ approval_id: string; status: string }>(`/api/cases/${caseId}/runs/${runId}/approvals`, {
    method: "POST", body: JSON.stringify(body),
  }),
  trace: async (caseId: string, runId: string): Promise<Blob> => {
    const res = await authedFetch(`${API}/api/cases/${caseId}/runs/${runId}/trace`);
    if (!res.ok) throw new ApiError(res.status, "error", "Could not download the trace.");
    return res.blob();
  },
};
