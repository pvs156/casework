"use client";

import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { API, REPLAY_ONLY, api, getSession, setReauth, setSession, type Role, type Session } from "./api";

interface Ctx {
  session: Session | null;
  ready: boolean;
  error: string | null;
  switchRole: (role: Role) => Promise<void>;
}
const SessionCtx = createContext<Ctx>({ session: null, ready: false, error: null, switchRole: async () => {} });
export const useSession = () => useContext(SessionCtx);

/** Demo-only session: the role switch logs in as the seeded operator or lead. Not a production auth design. */
export function SessionProvider({ children }: { children: ReactNode }) {
  const [session, setSess] = useState<Session | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const login = useCallback(async (role: Role) => {
    try {
      const s = await api.login(role);
      setSession(s);
      setSess(s);
      setError(null);
    } catch {
      setError(`Cannot reach the Casework API at ${API}. Start it with "python -m casework.cli serve" and make sure demo credentials are seeded.`);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    setReauth(async () => {
      try {
        const s = await api.login(getSession()?.role ?? "support_operator");
        setSession(s);
        setSess(s);
        return true;
      } catch {
        return false;
      }
    });
    return () => setReauth(null);
  }, []);

  useEffect(() => {
    if (REPLAY_ONLY) return;
    const existing = getSession();
    if (existing) {
      setSess(existing);
      setReady(true);
    } else {
      void login("support_operator");
    }
  }, [login]);

  return <SessionCtx.Provider value={{ session, ready, error, switchRole: login }}>{children}</SessionCtx.Provider>;
}
