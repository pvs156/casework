import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import maya from "../public/replays/maya-run.json";
import ReplayPage from "@/app/replay/page";
import { Timeline } from "@/components/Timeline";
import { api, authedFetch, setReauth, setSession, type EventEnvelope } from "@/lib/api";

vi.mock("next/link", () => ({ default: ({ href, children, ...p }: any) => <a href={href} {...p}>{children}</a> }));

const json = (status: number, body: unknown) => ({ ok: status < 400, status, statusText: "x", json: async () => body });
const events = maya.events as unknown as EventEnvelope[];

afterEach(() => { vi.unstubAllGlobals(); setReauth(null); window.sessionStorage.clear(); });

describe("session recovery covers the trace download and the event stream", () => {
  it("authedFetch retries a 401 once with the fresh token", async () => {
    setSession({ token: "old", role: "support_lead", operator_id: "lead_demo" });
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: any) => {
      calls.push(`${url.split("/api")[1]} ${init.headers.Authorization ?? ""}`);
      if (url.endsWith("/api/demo/login")) return json(200, { token: "new", role: "support_lead", operator_id: "lead_demo" });
      return init.headers.Authorization === "Bearer old" ? json(401, {}) : json(200, { ok: true });
    }));
    setReauth(async () => { setSession(await api.login("support_lead")); return true; });
    const res = await authedFetch("http://x/api/cases/c/runs/r/events", { headers: { Accept: "text/event-stream" } });
    expect(res.status).toBe(200);
    expect(calls).toEqual(["/cases/c/runs/r/events Bearer old", "/demo/login ", "/cases/c/runs/r/events Bearer new"]);
  });

  it("api.trace goes through the same recovery", async () => {
    setSession({ token: "old", role: "support_lead", operator_id: "lead_demo" });
    vi.stubGlobal("fetch", vi.fn(async (url: string, init: any) => {
      if (url.endsWith("/api/demo/login")) return json(200, { token: "new", role: "support_lead", operator_id: "lead_demo" });
      return init.headers.Authorization === "Bearer old" ? json(401, {}) : { ok: true, status: 200, blob: async () => new Blob(["{}"]) };
    }));
    setReauth(async () => { setSession(await api.login("support_lead")); return true; });
    await expect(api.trace("c", "r")).resolves.toBeInstanceOf(Blob);
  });
});

describe("timeline durations are text, not links", () => {
  it("renders the tool duration as plain text and only receipt ids as links", () => {
    const evs = [
      { run_id: "r", sequence: 1, node: "investigate", type: "tool_requested", timestamp: "", trace_id: "", schema_version: "1", payload: { tool: "get_order", why: "w" } },
      { run_id: "r", sequence: 2, node: "investigate", type: "tool_returned", timestamp: "", trace_id: "", schema_version: "1", payload: { tool: "get_order", attempt: 0, error: null, receipt_id: "rcpt_1", duration_ms: 12 } },
    ] as EventEnvelope[];
    const { container } = render(<Timeline events={evs} />);
    expect([...container.querySelectorAll("a.chip")].map((a) => a.getAttribute("href"))).toEqual(["#rcpt_1"]);
    expect(screen.getByText("12 ms").tagName).toBe("SPAN");
    expect(container.querySelector('a[href="#12 ms"]')).toBeNull();
  });
});

describe("no dead in-page links", () => {
  it("every #anchor on the replay page points at an element that exists, whichever station is selected", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => maya })));
    const { container } = render(<ReplayPage />);
    await screen.findByText(/Recorded replay, not a live system/);
    fireEvent.change(screen.getByLabelText("Replay position"), { target: { value: String(events.length) } });
    const canvas = within(screen.getByTestId("floor-canvas"));
    for (const name of [/Investigator/, /Policy researcher/, /Skeptic/, /Execute/]) {
      await userEvent.click(canvas.getByRole("button", { name }));
      const dead = [...container.querySelectorAll('a[href^="#"]')].map((a) => a.getAttribute("href")!.slice(1))
        .filter((id) => !container.ownerDocument.getElementById(id));
      expect(dead, `dead links after selecting ${String(name)}`).toEqual([]);
    }
  });
});
