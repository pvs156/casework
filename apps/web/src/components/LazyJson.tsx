"use client";

import { useState, type ReactNode } from "react";

/** A "show the raw JSON" disclosure that only renders the (often large) JSON once it is opened. */
export function LazyJson({ summary, value, footer }: { summary: string; value: unknown; footer?: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="raw" onToggle={(e) => setOpen((e.currentTarget as HTMLDetailsElement).open)}>
      <summary>{summary}</summary>
      {open && (
        <>
          <pre>{JSON.stringify(value, null, 2)}</pre>
          {footer}
        </>
      )}
    </details>
  );
}
