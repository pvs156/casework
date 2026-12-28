"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import type { Role } from "@/lib/api";
import { SessionProvider, useSession } from "@/lib/session";

function Header() {
  const { session, switchRole } = useSession();
  const onReplay = usePathname() === "/replay";
  return (
    <header className={onReplay ? "topbar topbar-stage" : "topbar"}>
      <Link href="/" className="brand">Casework</Link>
      <span className="small" title="All people, orders and payments are fictional">Fictional data</span>
      <span className="spacer" />
      {onReplay ? <a href="https://github.com/pvs156/casework">Code on GitHub</a> : <Link href="/replay">Watch a recorded run</Link>}
      {session && <label className="demo-role">
        <span className="small muted">Demo (not real auth): </span>
        <select
          aria-label="Demo role"
          value={session?.role ?? "support_operator"}
          onChange={(e) => void switchRole(e.target.value as Role)}
        >
          <option value="support_operator">operator</option>
          <option value="support_lead">support lead</option>
        </select>
      </label>}
    </header>
  );
}

function Gate({ children }: { children: ReactNode }) {
  const { session, ready, error } = useSession();
  const path = usePathname();
  if (path === "/replay") return <>{children}</>; // the recorded replay needs no API and no sign-in
  if (!ready) return <p className="muted pad">Signing in to the demo…</p>;
  if (error || !session) return <p className="banner banner-bad pad" role="alert">{error ?? "Not signed in."}</p>;
  // re-mount on role change so every view refetches with the new permissions
  return <div key={session.role}>{children}</div>;
}

export function AppShell({ children }: { children: ReactNode }) {
  const onReplay = usePathname() === "/replay"; // the replay lays out its own full-width bands
  return (
    <SessionProvider>
      <Header />
      <main id="main" className={onReplay ? undefined : "main"}>
        <Gate>{children}</Gate>
      </main>
    </SessionProvider>
  );
}
