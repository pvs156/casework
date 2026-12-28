import type { Metadata } from "next";
import { Archivo } from "next/font/google";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

/** One family at two widths: condensed for headings and form labels, normal for reading. */
const archivo = Archivo({ subsets: ["latin"], axes: ["wdth"], display: "swap", variable: "--font-archivo" });

export const metadata: Metadata = {
  title: "Casework",
  description: "A support desk run by AI agents that read the records, challenge each other, and wait for a person before any money moves.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en" className={archivo.variable}>
      <body>
        <a href="#main" className="skip">Skip to content</a>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
