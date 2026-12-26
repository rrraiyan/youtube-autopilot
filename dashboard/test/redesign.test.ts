import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const noKey: any = { ...owner, GITHUB_TOKEN: "" };
const get = (p: string, e = owner) => worker.fetch(new Request(`${L}${p}`), e);
const post = async (p: string, form: Record<string, string> = {}, e = noKey) =>
  decodeURIComponent((await worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(form) }), e)).headers.get("location") ?? "");
const engine = (p: string, body: unknown) =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: JSON.stringify(body) }), env);
const row = (id: string) => env.DB.prepare("SELECT status, detail, rerun, resume FROM episodes WHERE id = ?").bind(id).first<any>();
const PIC = `data:image/png;base64,${btoa("picture")}`;

beforeEach(async () => {
  for (const t of ["episodes", "shorts", "show_media", "engine_status"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
});
afterEach(() => vi.unstubAllGlobals());

describe("cancelling an episode", () => {
  it("works while it is in line or parked for the free allowance", async () => {
    await engine("/api/episodes/a", { status: "queued" });
    await engine("/api/episodes/b", { status: "waiting", stage: "voices", detail: "Waiting for a free daily allowance (voices reset at 14:00 Dhaka time). It continues by itself." });
    for (const id of ["a", "b"]) {
      expect(await (await get(`/episodes/${id}`)).text()).toContain(`action="/episodes/${id}/cancel"`);
      expect(await post(`/episodes/${id}/cancel`)).toContain("Cancelled.");
      expect(await row(id)).toMatchObject({ status: "rejected", rerun: 0, resume: 0 });
    }
  });

  it("is refused while it is being made or already finished", async () => {
    await engine("/api/episodes/a", { status: "running", stage: "voices" });
    await engine("/api/episodes/b", { status: "waiting", stage: "voices", detail: "voices: stopped (attempt 3); waiting 5 min" });
    await engine("/api/episodes/c", { status: "approved", stage: "done" });
    for (const [id, status] of [["a", "running"], ["b", "waiting"], ["c", "approved"]]) {
      expect(await (await get(`/episodes/${id}`)).text()).not.toContain("/cancel");
      expect(await post(`/episodes/${id}/cancel`)).toContain("can't be cancelled");
      expect((await row(id)).status).toBe(status);
    }
  });
});

describe("pictures", () => {
  it("are sent as files, and only stored pictures are", async () => {
    await engine("/api/shows/s1", { name: "One", status: "ready" });
    await engine("/api/shows/s1/media", { kind: "place", name: "room", data: PIC });
    await engine("/api/episodes/e1", { series: "s1", stage: "done", status: "awaiting_approval" });
    expect(await (await get("/")).text()).toContain('src="/projects/s1/art/place/room"');
    const r = await get("/projects/s1/art/place/room");
    expect([r.status, r.headers.get("content-type"), await r.text()]).toEqual([200, "image/png", "picture"]);
    await engine("/api/episodes/e1/shorts/1", { title: "S", stamp: "a", cover: PIC });
    expect(await (await get("/")).text()).toContain('src="/episodes/e1/shorts/1/cover"');
    expect((await get("/episodes/e1/shorts/1/cover")).headers.get("content-type")).toBe("image/png");
    for (const p of ["/projects/s1/art/place/none", "/episodes/e1/shorts/9/cover"]) expect((await get(p)).status).toBe(404);
  });

  it("need signing in", async () => {
    await engine("/api/shows/s1/media", { kind: "place", name: "room", data: PIC });
    expect((await get("/projects/s1/art/place/room", env as any)).headers.get("content-type") ?? "").not.toContain("image");
  });
});

describe("starting the cloud by hand", () => {
  it("is offered while work waits, and starts the shows job", async () => {
    await engine("/api/episodes/a", { status: "queued" });
    expect(await (await get("/")).text()).toContain("Start the cloud now");
    const call = vi.fn(async (_: string, __: any) => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", call);
    expect(await post("/engine/start", {}, owner)).toContain("The cloud is starting");
    expect(call.mock.calls[0][0]).toContain("shows-engine.yml");
  });
  it("says so when the dashboard has no key", async () => {
    expect(await post("/engine/start")).toContain("can't be started from here yet");
  });
});

describe("settings", () => {
  it("shows what is connected without showing any value", async () => {
    const text = await (await get("/settings", { ...owner, S3_BUCKET: "" })).text();
    expect(text).toContain("Create starts the cloud straight away");
    expect(text).toContain("play here until the storage details are added");
    for (const secret of [env.GITHUB_TOKEN, env.S3_ACCESS_KEY_ID, env.S3_SECRET_ACCESS_KEY, env.ENGINE_TOKEN]) expect(text).not.toContain(secret);
  });
  it("leaves the explainers' posting times alone, since that page has no rows for them", async () => {
    const slots = () => env.DB.prepare("SELECT slots FROM shows WHERE slug = 'explainers'").first("slots");
    const before = await slots();
    await post("/projects/explainers/settings", { name: "Explainers" });
    expect(before).not.toBe("[]");
    expect(await slots()).toBe(before);
  });
});

it("no page mentions a PC", async () => {
  await engine("/api/shows/s1", { name: "One", status: "ready" });
  for (const status of ["queued", "waiting", "stopped", "awaiting_approval"]) await engine(`/api/episodes/${status}`, { series: "s1", status, stage: status === "awaiting_approval" ? "done" : "voices" });
  for (const p of ["/", "/new", "/projects", "/projects/new", "/projects/s1", "/projects/s1/settings", "/projects/explainers", "/calendar", "/results", "/library", "/episodes", "/videos", "/topics", "/comments", "/team", "/settings", "/episodes/queued", "/episodes/awaiting_approval"]) {
    for (const e of [owner, noKey]) expect(await (await get(p, e)).text(), p).not.toMatch(/\bPC\b|your computer|engine is off/);
  }
});

describe("the menu", () => {
  const html = async (p: string) => (await worker.fetch(new Request(`http://localhost${p}`), { ...env, DEV_NO_AUTH: "1" } as any)).text();
  const links = (h: string, from: string, to: string) => [...h.split(from)[1].split(to)[0].matchAll(/href="([^"]+)"/g)].map((m) => m[1]);

  it("has eight items, and three under More on a phone", async () => {
    const h = await html("/");
    expect(links(h, '<nav class="side">', "</nav>").slice(1)).toEqual(["/", "/projects", "/new", "/calendar", "/results", "/activity", "/library", "/settings"]);
    expect(links(h, '<div class="sheet">', "</nav>")).toEqual(["/activity", "/library", "/settings"]);
  });

  it("keeps every other page one tap from its section, with both marked", async () => {
    const sections: Record<string, string[]> = { "/results": ["/results", "/comments"], "/library": ["/library", "/episodes", "/videos", "/topics"], "/settings": ["/settings", "/channels", "/team"] };
    for (const [section, pages] of Object.entries(sections)) for (const p of pages) {
      const h = await html(p);
      expect(links(h, '<nav class="scroll"', "</nav>"), p).toEqual(pages);
      expect(h, p).toContain(`<a class="pill on" aria-current="page" href="${p}">`);
      expect(h.split('<nav class="side">')[1], p).toMatch(new RegExp(`href="${section}" class="on"`));
    }
    expect(await html("/calendar")).not.toContain('<nav class="scroll"');
  });
});
