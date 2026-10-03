import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

export const metadata: Metadata = {
  title: "Casework",
  description: "An AI support team that investigates across systems, shows its receipts, and asks before it acts.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <a href="#main" className="skip">Skip to content</a>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
