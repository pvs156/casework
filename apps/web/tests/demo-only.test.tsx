import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/replay" }));

beforeEach(() => { vi.resetModules(); sessionStorage.clear(); });
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

async function renderShell() {
  const fetchSpy = vi.fn(() => Promise.reject(new Error("no API")));
  vi.stubGlobal("fetch", fetchSpy);
  const { AppShell } = await import("@/components/AppShell");
  render(<AppShell><p>replay content</p></AppShell>);
  await new Promise((r) => setTimeout(r, 20));
  return fetchSpy;
}

test("replay-only build never calls the API", async () => {
  vi.stubEnv("NEXT_PUBLIC_REPLAY_ONLY", "1");
  const fetchSpy = await renderShell();
  expect(screen.getByText("replay content")).toBeTruthy();
  expect(fetchSpy).not.toHaveBeenCalled();
});

test("normal build still signs in to the demo API", async () => {
  vi.stubEnv("NEXT_PUBLIC_REPLAY_ONLY", "");
  const fetchSpy = await renderShell();
  expect(fetchSpy).toHaveBeenCalled();
});
