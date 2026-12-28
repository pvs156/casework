import type { Metadata } from "next";
import { Familjen_Grotesk } from "next/font/google";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

const familjen = Familjen_Grotesk({ subsets: ["latin"], display: "swap", variable: "--font-familjen" });

export const metadata: Metadata = {
  title: "Casework",
  description: "A support desk run by AI agents that read the records, challenge each other, and wait for a person before any money moves.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={familjen.variable}>
      <body>
        <a href="#main" className="skip">Skip to content</a>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
