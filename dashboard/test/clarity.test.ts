import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { sessionCookie } from "../src/password";

const LOCAL = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const engine = (path: string, body: unknown) =>
  worker.fetch(new Request(`${LOCAL}${path}`, { method: "POST", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: JSON.stringify(body) }), env);
const get = (path: string) => worker.fetch(new Request(`${LOCAL}${path}`), owner);
const post = (path: string, form: Record<string, string> = {}) =>
  worker.fetch(new Request(`${LOCAL}${path}`, { method: "POST", headers: { Origin: LOCAL }, body: new URLSearchParams(form) }), owner);
const location = (r: Response) => new URL(r.headers.get("location")!, LOCAL);

beforeEach(async () => {
  for (const t of ["episodes", "videos", "posts"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE slug = 'clear-show'").run();
});

describe("the dashboard says what happened", () => {
  it("confirms a new comment and jumps to it", async () => {
    await engine("/api/episodes/ep1", { title: "One", stage: "done", status: "awaiting_approval" });
    const to = location(await post("/episodes/ep1/comment", { text: "Louder music" }));
    expect(to.searchParams.get("msg")).toBe("Comment added.");
    expect(to.hash).toBe("#comments");
  });

  it("says the full episode has not been sent when it cannot be played", async () => {
    await engine("/api/episodes/ep1", { title: "One", stage: "done", status: "awaiting_approval" });
    expect(await (await get("/episodes/ep1")).text()).toContain("hasn't been sent here");
    await engine("/api/episodes/ep1", { video_url: "https://x.example/v.mp4" });
    expect(await (await get("/episodes/ep1")).text()).not.toContain("hasn't been sent here");
  });

  it("names a posting row that was left out, and does not for full or empty rows", async () => {
    await engine("/api/shows/clear-show", { name: "Clear", status: "ready" });
    const base = { name: "Clear", days0: "daily", time0: "13:00", type0: "short" };
    expect(location(await post("/projects/clear-show/settings", { ...base, days1: "fri", time1: "" })).searchParams.get("msg")).toContain("Posting row 2 was left out");
    expect(location(await post("/projects/clear-show/settings", base)).searchParams.get("msg")).not.toContain("left out");
  });

  it("gives a show added by the PC the usual posting times, and never resets edited ones", async () => {
    await engine("/api/shows/clear-show", { name: "Clear", status: "ready" });
    const slots = async () => JSON.parse((await env.DB.prepare("SELECT slots FROM shows WHERE slug = 'clear-show'").first<{ slots: string }>())!.slots);
    expect(await slots()).toHaveLength(3);
    await env.DB.prepare("UPDATE shows SET slots = '[]' WHERE slug = 'clear-show'").run();
    await engine("/api/shows/clear-show", { detail: "again" });
    expect(await slots()).toHaveLength(0);
  });

  it("shows a missing page with the menu", async () => {
    for (const path of ["/nope", "/videos/999", "/episodes/none"]) {
      const r = await get(path);
      expect(r.status).toBe(404);
      expect(await r.text()).toContain("<nav>");
    }
  });

  it("uses words, not codes, for an explainer's status", async () => {
    await env.DB.prepare("INSERT INTO videos (id, topic_id, profile, slug, status, created_at, updated_at) VALUES (5, 1, 'geography', 'a', 'awaiting_approval', '', '')").run();
    for (const path of ["/videos", "/videos/5"]) {
      const text = await (await get(path)).text();
      expect(text).toContain("Ready for your approval");
      expect(text).not.toContain(">awaiting_approval<");
    }
  });

  it("offers sign out to someone who signed in with the password", async () => {
    const e: any = { ...env, DASHBOARD_PASSWORD: "test-password", SESSION_SECRET: "s".repeat(32) };
    const cookie = (await sessionCookie(e, new URL(LOCAL))).split(";")[0];
    const r = await worker.fetch(new Request(`${LOCAL}/team`, { headers: { Cookie: cookie } }), e);
    expect(await r.text()).toContain('href="/logout"');
  });
});
