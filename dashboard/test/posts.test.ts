import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { schedule, slotTimes, when } from "../src/posts";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: Record<string, string> = {}) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (method: string, p: string, body?: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method, headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined }), env);
const rows = async () => (await env.DB.prepare("SELECT * FROM posts ORDER BY slot_at").all<any>()).results;
const SLOTS = [{ days: "daily", time: "13:00", type: "short" }, { days: "daily", time: "21:00", type: "short" }, { days: "fri", time: "20:00", type: "video" }];
const short = (stamp = "a") => ({ title: "S", stamp, seconds: 20 });
const soon = (mins: number) => new Date(Date.now() + mins * 60_000).toISOString();

beforeEach(async () => {
  for (const t of ["posts", "shorts", "episodes", "shows", "allowance"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("INSERT INTO shows (slug, name, genre, language, premise, status, created_at, updated_at, slots) VALUES ('com', 'Com', 'comedy', 'bangla', 'p', 'ready', 'x', 'x', ?)").bind(JSON.stringify(SLOTS)).run();
  await engine("POST", "/api/episodes/ep", { title: "Ep", series: "com", stage: "done", status: "awaiting_approval" });
  for (const n of [1, 2, 3]) await engine("POST", `/api/episodes/ep/shorts/${n}`, short());
});

describe("slots", () => {
  it("are Dhaka times, in order, on the right weekdays", () => {
    const from = Date.parse("2026-12-24T08:00:00Z"); // Thursday 14:00 in Dhaka: today's 13:00 has gone
    expect(slotTimes(SLOTS, from, 2).map((x) => x.at)).toEqual(["2026-12-24T15:00:00.000Z", "2026-12-25T07:00:00.000Z", "2026-12-25T14:00:00.000Z", "2026-12-25T15:00:00.000Z"]);
    expect(when("2026-12-25T14:00:00.000Z")).toBe("Fri 25 Dec, 20:00");
    // 01:00 in Dhaka on Friday is still Thursday in UTC
    expect(slotTimes([{ days: "fri", time: "01:00", type: "any" }], Date.parse("2026-12-24T00:00:00Z"), 3).map((x) => x.at)).toEqual(["2026-12-24T19:00:00.000Z"]);
  });
});

describe("approving", () => {
  it("gives each video its own slot of the right kind", async () => {
    await post("/episodes/ep/shorts/approve-all");
    await post("/episodes/ep/approve");
    const r = await rows();
    expect(r).toHaveLength(4);
    expect(new Set(r.map((x) => x.slot_at)).size).toBe(4);
    expect(r.filter((x) => x.type === "video").map((x) => when(x.slot_at))[0]).toMatch(/^Fri .*20:00$/);
    expect(r.filter((x) => x.type === "short").map((x) => x.n)).toEqual([1, 2, 3]);
    await post("/episodes/ep/shorts/1/approve", { title: "S" }); // twice: no second post
    expect(await rows()).toHaveLength(4);
    expect(await get("/calendar")).toContain("YouTube is not connected yet");
  });

  it("two at the same moment never share a slot", async () => {
    await Promise.all([1, 2, 3].map((n) => schedule(env as any, "com", "ep", n)));
    expect(new Set((await rows()).map((x) => x.slot_at)).size).toBe(3);
  });

  it("rejecting or a new cut takes it off; no slot of its kind says so", async () => {
    await post("/episodes/ep/shorts/approve-all");
    await post("/episodes/ep/shorts/1/reject");
    await engine("POST", "/api/episodes/ep/shorts/2", short("b"));
    expect((await rows()).map((x) => x.n)).toEqual([3]);
    await env.DB.prepare("UPDATE shows SET slots = '[]'").run();
    const res = await post("/episodes/ep/approve");
    expect(decodeURIComponent(res.headers.get("location")!)).toContain("No posting slot");
    expect(await get("/calendar")).toContain("Approved, not scheduled");
  });

  it("move, take off and put back", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const [a] = await rows();
    await post(`/calendar/${a.id}/later`);
    expect((await rows())[0].slot_at > a.slot_at).toBe(true);
    await post(`/calendar/${a.id}/off`);
    expect(await rows()).toHaveLength(0);
    await post("/calendar/add/ep/1");
    expect(await rows()).toHaveLength(1);
    await post("/calendar/add/ep/2"); // never approved
    expect(await rows()).toHaveLength(1);
  });
});

describe("the uploader", () => {
  const due = async () => (await (await engine("GET", "/api/posts?shows=com")).json()) as any;
  it("needs the token, and gets only approved videos of the next day", async () => {
    expect((await engine("GET", "/api/posts?shows=com", undefined, "no")).status).toBe(401);
    await post("/episodes/ep/shorts/approve-all");
    const r = await rows();
    await env.DB.batch([env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(60), r[0].id), env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(90), r[1].id), env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(3000), r[2].id)]);
    await env.DB.prepare("UPDATE shorts SET status = 'awaiting_approval' WHERE n = 2").run();
    const d = await due();
    expect(d.due.map((x: any) => [x.n, x.title, x.stamp, x.genre])).toEqual([[1, "S", "a", "comedy"]]);
    expect(((await (await engine("GET", "/api/posts?shows=")).json()) as any).due).toEqual([]);
  });

  it("missed slots move on, one per slot, instead of going out together", async () => {
    await post("/episodes/ep/shorts/approve-all");
    for (const [i, x] of (await rows()).entries()) await env.DB.prepare("UPDATE posts SET slot_at = ? WHERE id = ?").bind(soon(-600 - i), x.id).run();
    await due();
    const r = await rows();
    expect(r.every((x) => x.slot_at > new Date().toISOString())).toBe(true);
    expect(new Set(r.map((x) => x.slot_at)).size).toBe(3);
  });

  it("a video can be taken once; then it cannot be moved or rejected away", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "abcdef12345" })).status).toBe(409);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploading" })).status).toBe(200);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploading" })).status).toBe(409);
    await post(`/calendar/${id}/off`);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "\"><script>" })).status).toBe(400);
    expect((await engine("POST", `/api/posts/${id}`, { status: "uploaded", youtube_id: "abcdef12345" })).status).toBe(200);
    const res = await post("/episodes/ep/shorts/1/reject");
    expect(decodeURIComponent(res.headers.get("location")!)).toContain("YouTube Studio");
    expect(await get("/calendar")).toContain("https://youtu.be/abcdef12345");
  });

  it("an upload cut off is failed, not repeated by itself", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    await engine("POST", `/api/posts/${id}`, { status: "uploading" });
    await env.DB.prepare("UPDATE posts SET updated_at = ?").bind(soon(-180)).run();
    expect((await due()).due).toEqual([]);
    expect(await get("/")).toContain("Check YouTube Studio");
    await post(`/calendar/${id}/retry`);
    expect((await rows())[0].status).toBe("scheduled");
  });

  it("shows the channel, a sign-in problem, and results", async () => {
    await engine("POST", "/api/youtube/com", { channel: "Meeting & Friends" });
    expect(await get("/projects/com")).toContain("Meeting &amp; Friends ✓");
    expect(await get("/calendar")).not.toContain("not connected yet");
    await engine("POST", "/api/youtube/com", { problem: "Sign in again" });
    expect(await get("/calendar")).toContain("Sign in again");
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    const id = (await rows())[0].id;
    await env.DB.prepare("UPDATE posts SET status = 'uploaded', youtube_id = 'abcdef12345', slot_at = ?").bind(soon(-60)).run();
    await engine("POST", `/api/posts/${id}`, { stats: { views: 1234, minutes: 90, avg_pct: 61.4, subs: 3 } });
    await engine("POST", `/api/posts/${id}`, { stats: { views: 1300 } });
    const html = await get("/results");
    for (const x of ["1,300", "1.5", "61%"]) expect(html).toContain(x);
  });

  it("results reach the ideas writer, and the budget meter shows what is left", async () => {
    await post("/episodes/ep/shorts/1/approve", { title: "S" });
    await env.DB.prepare("UPDATE posts SET status = 'uploaded', views = 500, avg_pct = 71.6").run();
    const ctx = (await (await engine("GET", "/api/shows/com/context")).json()) as any;
    expect(ctx.episodes[0].results).toBe('Short "S": 500 views, 72% watched');
    await engine("POST", "/api/engine", { usage: [{ label: "Voice requests", used: 4, limit: 10, resets: soon(60) }, { label: "Old", used: 9, limit: 10, resets: soon(-60) }] });
    const html = await get("/");
    expect(html).toContain("<b>6</b> of about 10 left");
    expect(html).toContain("<b>10</b> of about 10 left"); // that day is over
  });
});
