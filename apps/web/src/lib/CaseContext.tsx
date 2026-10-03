"use client";

import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, type CaseDetail, type EventEnvelope, type Run } from "./api";
import { streamEvents } from "./sse";

interface Ctx {
  detail: CaseDetail | null;
  run: Run | null;
  events: EventEnvelope[];
  streamLost: boolean;
  error: ApiError | null;
  loading: boolean;
  reload: () => Promise<void>;
  startRun: () => Promise<void>;
}
const CaseCtx = createContext<Ctx | null>(null);
export function useCase(): Ctx {
  const c = useContext(CaseCtx);
  if (!c) throw new Error("useCase must be used inside CaseProvider");
  return c;
}

const REFRESH_ON = new Set(["node_completed", "approval_requested", "approval_recorded", "action_executed", "run_completed", "run_failed"]);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

export function CaseProvider({ caseId, children }: { caseId: string; children: ReactNode }) {
  const [detail, setDetail] = useState<CaseDetail | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<EventEnvelope[]>([]);
  const [streamLost, setStreamLost] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const reload = useCallback(async () => {
    try {
      const d = await api.getCase(caseId);
      setDetail(d);
      setRun(d.latest_run);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, "network", "Could not load the case."));
    } finally {
      setLoading(false);
    }
  }, [caseId]);

  const refreshSoon = useCallback(() => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void reload(), 120);
  }, [reload]);

  useEffect(() => {
    void reload();
    return () => {
      if (timer.current) clearTimeout(timer.current);
    };
  }, [reload]);

  const runId = run?.run_id ?? null;
  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    const ctrl = new AbortController();
    const seq = { last: 0 };
    setEvents([]);
    (async () => {
      let attempt = 0;
      while (!cancelled) {
        try {
          const r = await streamEvents(caseId, runId, seq.last, (e) => {
            seq.last = e.sequence;
            setEvents((prev) => (prev.some((p) => p.sequence === e.sequence) ? prev : [...prev, e]));
            if (REFRESH_ON.has(e.type)) refreshSoon();
          }, ctrl.signal);
          setStreamLost(false);
          if (r === "ended") {
            refreshSoon();
            return;
          }
        } catch {
          if (cancelled) return;
          setStreamLost(true); // show the last persisted event; never invent progress
          await sleep(Math.min(1000 * 2 ** attempt, 8000));
          attempt += 1;
        }
      }
    })();
    return () => {
      cancelled = true;
      ctrl.abort();
    };
  }, [caseId, runId, refreshSoon]);

  const startRun = useCallback(async () => {
    await api.startRun(caseId);
    await reload();
  }, [caseId, reload]);

  return (
    <CaseCtx.Provider value={{ detail, run, events, streamLost, error, loading, reload, startRun }}>{children}</CaseCtx.Provider>
  );
}
