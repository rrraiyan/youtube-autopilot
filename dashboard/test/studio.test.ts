import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: Record<string, string>) =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM episodes").run();
  await env.DB.prepare("DELETE FROM topics").run();
  await env.DB.prepare("DELETE FROM videos").run();
});

describe("New", () => {
  it("offers both shows", async () => {
    const html = await get("/new");
    expect(html).toContain(`value="story"`);
    expect(html).toContain('value="explainer"');
  });

  it("starts a sitcom story in one step, queued for the PC with the idea", async () => {
    const res = await post("/new", { kind: "sitcom", brief: "Abbu vs the landlord\nSamira films it" });
    expect(res.status).toBe(303);
    const e: any = await env.DB.prepare("SELECT * FROM episodes").first();
    expect(e.status).toBe("queued");
    expect(e.stage).toBe("script");
    expect(e.brief).toBe("Abbu vs the landlord\nSamira films it");
    expect(e.title).toBe("Abbu vs the landlord");
    const api = await worker.fetch(new Request(`${L}/api/episodes`, { headers: { Authorization: "Bearer engine-secret-token" } }), env);
    expect(((await api.json()) as any).episodes[0].brief).toContain("landlord");
  });

  it("starts an explainer as a first-in-line topic and asks GitHub to make it", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const res = await post("/new", { kind: "explainer", brief: "Why Dhaka floods\nfocus on drains" });
    const t: any = await env.DB.prepare("SELECT * FROM topics").first();
    expect(t.title).toBe("Why Dhaka floods");
    expect(t.detail).toBe("focus on drains");
    expect(t.status).toBe("approved");
    expect(String(spy.mock.calls[0][0])).toContain("engine-make.yml");
    expect(decodeURIComponent(res.headers.get("location")!)).toContain("Explainer started");
    spy.mockRestore();
  });

  it("refuses an empty idea or no show", async () => {
    await post("/new", { kind: "sitcom", brief: "  " });
    await post("/new", { kind: "", brief: "x" });
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM episodes").first<any>()).n).toBe(0);
  });
});

describe("Needs you and Library", () => {
  const ep = (id: string, status: string) =>
    env.DB.prepare("INSERT INTO episodes (id, title, stage, status, created_at, updated_at) VALUES (?, ?, 'voices', ?, 'x', ?)").bind(id, `T-${id}`, status, `2026-12-19T0${id.length}`).run();

  it("Today: approvals first, then stuck runs with Continue, then what is running", async () => {
    await ep("a", "awaiting_approval");
    await ep("cc", "stopped");
    await ep("bb", "waiting");
    const html = await get("/");
    expect(html).toContain('action="/episodes/a/approve"');
    expect(html).toContain('action="/episodes/cc/continue"');
    expect(html).not.toContain('action="/episodes/bb/continue"');
    expect(html.indexOf("T-a")).toBeLessThan(html.indexOf("T-cc"));
    expect(html.indexOf("T-cc")).toBeLessThan(html.indexOf('<h2 id="making">'));
    expect(html.indexOf("T-bb")).toBeGreaterThan(html.indexOf('<h2 id="making">'));
  });

  it("Today: an explainer being made shows its step and links to its page", async () => {
    const t = await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('science', 'Black holes', 'manual', 'making', 'x')").run();
    const v = await env.DB.prepare("INSERT INTO videos (topic_id, profile, metadata, created_at, updated_at) VALUES (?, 'science', ?, 'x', '2026-12-23T14:05:00.000Z')")
      .bind(t.meta.last_row_id, JSON.stringify({ progress: "Long video: voicing 80 sentences" })).run();
    const html = await get("/");
    expect(html).toContain(`href="/videos/${v.meta.last_row_id}"`);
    expect(html).toContain("Long video: voicing 80 sentences");
    expect(html).toContain("20:05"); // Dhaka time
  });

  it("library lists both shows", async () => {
    await ep("a", "approved");
    await env.DB.prepare("INSERT INTO videos (topic_id, profile, slug, status, metadata, created_at, updated_at) VALUES (1, 'geography', 'slug', 'published', ?, 'x', 'y')").bind(JSON.stringify({ title: "Rivers" })).run();
    const html = await get("/library");
    expect(html).toContain("T-a");
    expect(html).toContain("Rivers");
  });

  it("says when nothing needs you", async () => {
    await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('geography', 'x', 'manual', 'approved', 'x')").run();
    const html = await get("/");
    expect(html).toContain("Nothing waiting for approval.");
    expect(html).not.toContain("Needs a hand");
  });
});
