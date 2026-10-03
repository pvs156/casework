import { afterEach, describe, expect, it, vi } from "vitest";
import { api, setReauth, setSession } from "@/lib/api";

const json = (status: number, body: unknown) => ({ ok: status < 400, status, statusText: "x", json: async () => body });

afterEach(() => { vi.unstubAllGlobals(); setReauth(null); window.sessionStorage.clear(); });

describe("stale demo token", () => {
  it("re-logs in once and retries the request with the fresh token", async () => {
    setSession({ token: "old", role: "support_lead", operator_id: "lead_demo" });
    const seen: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: any) => {
      seen.push(`${url.split("/api")[1]} ${init.headers.Authorization ?? ""}`);
      if (url.endsWith("/api/cases") && init.headers.Authorization === "Bearer old") return json(401, { code: "unauthenticated", message: "The session token is not valid." });
      if (url.endsWith("/api/demo/login")) return json(200, { token: "new", role: "support_lead", operator_id: "lead_demo" });
      return json(200, { cases: [] });
    }));
    setReauth(async () => { setSession(await api.login("support_lead")); return true; });
    await expect(api.cases()).resolves.toEqual({ cases: [] });
    expect(seen).toEqual(["/cases Bearer old", "/demo/login ", "/cases Bearer new"]);
  });

  it("does not loop: a second 401 after re-login is reported as an error", async () => {
    setSession({ token: "old", role: "support_operator", operator_id: "operator_demo" });
    const fetchMock = vi.fn(async (url: string) => (url.endsWith("/api/demo/login")
      ? json(200, { token: "new", role: "support_operator", operator_id: "operator_demo" })
      : json(401, { code: "unauthenticated", message: "nope" })));
    vi.stubGlobal("fetch", fetchMock);
    setReauth(async () => { setSession(await api.login("support_operator")); return true; });
    await expect(api.cases()).rejects.toMatchObject({ status: 401 });
    expect(fetchMock.mock.calls.filter(([u]) => String(u).endsWith("/api/cases"))).toHaveLength(2); // original + exactly one retry
  });

  it("without a registered re-login a 401 is simply an error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(401, { code: "unauthenticated", message: "no" })));
    await expect(api.cases()).rejects.toMatchObject({ status: 401, code: "unauthenticated" });
  });
});
