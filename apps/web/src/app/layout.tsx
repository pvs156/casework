import type { Metadata } from "next";
import { Familjen_Grotesk } from "next/font/google";
import type { ReactNode } from "react";
import { AppShell } from "@/components/AppShell";
import "./globals.css";

const familjen = Familjen_Grotesk({ subsets: ["latin"], display: "swap", variable: "--font-familjen" });

const title = "Casework";
const description = "A support desk run by AI agents that read the records, challenge each other, and wait for a person before any money moves.";

// The share picture is app/opengraph-image.png; Next adds its tags to every page.
export const metadata: Metadata = {
  metadataBase: new URL("https://casework-theta.vercel.app"),
  title,
  description,
  openGraph: { title, description, siteName: title, type: "website", url: "/replay" },
  twitter: { card: "summary_large_image" },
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
