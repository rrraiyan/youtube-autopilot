import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { sessionCookie, sha256hex } from "../src/password";

const L = "http://localhost", owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const team: any = { ...env, GITHUB_TOKEN: "", DASHBOARD_PASSWORD: "correct horse", SESSION_SECRET: "s".repeat(40) };
const get = (p: string, e = owner, cookie = "") => worker.fetch(new Request(`${L}${p}`, { headers: { Cookie: cookie } }), e);
const text = async (p: string, e = owner, cookie = "") => (await get(p, e, cookie)).text();
const post = (p: string, form: Record<string, string>, e = owner, cookie = "") => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L, Cookie: cookie }, body: new URLSearchParams(form) }), e);
const engine = (p: string, body?: unknown, key = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${key}` }, body: body === undefined ? undefined : JSON.stringify(body) }), env as any);
const to = (r: Response) => decodeURIComponent(r.headers.get("location") ?? "");
let n = 0;
const line = (o: Record<string, unknown> = {}) => ({ uid: `entry-${String(++n).padStart(6, "0")}`, at: new Date(Date.now() - 60_000 + n).toISOString(), kind: "ai", task: "Write the script", provider: "claude", model: "opus", seconds: 75, ok: true, asked: "Write <b>it</b>", answered: '{"title":"Phone"}', ...o });
const KEY = `te_${"k".repeat(32)}`;
const rai = async () => (await sessionCookie(team, new URL(L), `i${(await env.DB.prepare("SELECT id FROM invites").first<any>()).id}`)).split(";")[0];
const choices = async (key?: string) => ((await (await engine("/api/ais", undefined, key)).json()) as any).choices;

beforeEach(async () => {
  for (const t of ["ai_log", "ai_choices", "episodes", "topics", "videos", "invites", "activity"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  for (const [id, by] of [["ep1", ""], ["ep2", "invite:rai"]]) await env.DB.prepare("INSERT INTO episodes (id, series, title, stage, status, run_by, created_at, updated_at) VALUES (?, 's1', 'The phone', 'script', 'running', ?, '2026-12-26T10:00:00Z', '2026-12-26T10:00:00Z')").bind(id, by).run();
  await env.DB.prepare("INSERT INTO invites (name, key_hash, engine_hash, created_at) VALUES ('rai', 'x', ?, '')").bind(await sha256hex(KEY)).run();
});

describe("the log", () => {
  it("shows who did what on the episode's page, every step on its own page, and the full text of one", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line(), line({ ok: false, error: "status 429", answered: "", provider: "claude", model: "opus" }),
      line({ kind: "switch", was: "claude:opus", provider: "gemini", model: "gemini-3.8-flash", note: "its allowance is used up", ok: null }), line({ kind: "work", task: "Draw the episode", provider: "", model: "", seconds: 700 })] });
    const page = await text("/episodes/ep1");
    expect(page).toContain("Who did what");
    expect(page).toContain("2 requests");
    const all = await text("/log/e:ep1");
    expect(all).toContain("Gemini 3.8 Flash took over");
    expect(all).toContain("Claude Opus was doing &quot;Write the script&quot;, but its allowance is used up.");
    expect(all).toContain("Ordinary code, no AI, 12 minutes");
    expect(all).toContain('data-poll="8"');
    const one = await text(/\/log\/entry\/\d+/.exec(all)![0]);
    expect(one).toContain("Write &lt;b&gt;it&lt;/b&gt;");
    expect(one).toContain("&quot;title&quot;: &quot;Phone&quot;");
    expect(await text("/log")).toContain("2 AI requests, 1 failed, another AI took over once");
  });

  it("shows an AI at work, then its result, and keeps an entry sent twice once", async () => {
    const begun = line({ ok: null, seconds: null, asked: "", answered: "" }), done = { ...begun, ok: true, seconds: 5, answered: "done" };
    await engine("/api/log", { ref: "e:ep1", entries: [begun] });
    expect(await text("/log/e:ep1")).toContain("Working now");
    await engine("/api/log", { ref: "e:ep1", entries: [done] });
    await engine("/api/log", { ref: "e:ep1", entries: [begun, done] });
    expect(await text("/log/e:ep1")).not.toContain("Working now");
    expect((await env.DB.prepare("SELECT ok, answered FROM ai_log").all()).results).toEqual([{ ok: 1, answered: "done" }]);
  });

  it("says so when an AI never reported back", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line({ ok: null, seconds: null, at: new Date(Date.now() - 3600_000).toISOString() })] });
    expect(await text("/log/e:ep1")).toContain("Never finished");
  });

  it("clears the long texts after 90 days and keeps the line", async () => {
    await engine("/api/log", { ref: "e:ep1", entries: [line({ at: "2026-01-01T00:00:00Z" })] });
    expect(await env.DB.prepare("SELECT asked, answered, kept, task FROM ai_log").first()).toEqual({ asked: "", answered: "", kept: 0, task: "Write the script" });
  });

  it("takes entries only from an engine, and from a teammate's only for their own work", async () => {
    expect((await engine("/api/log", { ref: "e:ep1", entries: [line()] }, "wrong")).status).toBe(401);
    expect((await engine("/api/log", { ref: "e:ep1", entries: [line()] }, KEY)).status).toBe(403);
    expect((await engine("/api/log", { ref: "t:1", entries: [line()] }, KEY)).status).toBe(403);
    expect((await engine("/api/log", { ref: "e:ep2", entries: [line()] }, KEY)).status).toBe(200);
    for (const bad of [{ ref: "x:1", entries: [line()] }, { ref: "e:ep1", entries: [] }, { ref: "e:ep1", entries: [line({ kind: "odd" })] }]) expect((await engine("/api/log", bad)).status).toBe(400);
  });

  it("needs a sign-in to read", async () => {
    expect(await text("/log/e:ep1", team)).not.toContain("The phone");
    expect((await get("/log/e:nothing")).status).toBe(404);
    expect((await get("/log/entry/999999")).status).toBe(404);
  });
});

describe("choosing the AIs", () => {
  it("starts from today's setup, saves a choice for the engine and goes back", async () => {
    expect(await choices()).toEqual({});
    expect(await text("/ais")).toContain('<option value="">Claude Opus (usual)</option>');
    expect(to(await post("/ais", { "show.write": "gemini:gemini-helium", "show.judge": "" }))).toContain("Saved.");
    expect(await choices()).toEqual({ "show.write": "gemini:gemini-helium" });
    expect(await text("/ais")).toContain('<option value="gemini:gemini-helium" selected>');
    await post("/ais", { "show.write": "" });
    expect(await choices()).toEqual({});
  });

  it("refuses an AI that is not offered for the step", async () => {
    expect(to(await post("/ais", { "show.voice": "claude:opus" }))).toContain("Not saved");
    expect(await choices()).toEqual({});
  });

  it("keeps each person's choices to their own work, and explainers with the owner", async () => {
    const theirs = await text("/ais", team, await rai());
    expect(theirs).toContain("Explainers run on the owner's setup");
    expect(theirs).not.toContain("explainer.write");
    await post("/ais", { "show.write": "claude:haiku", "explainer.write": "claude:opus" }, team, await rai());
    expect(await choices()).toEqual({});
    expect(await choices(KEY)).toEqual({ "show.write": "claude:haiku" });
  });

  it("remembers who asked for an explainer, so the owner's Claude is never used for a teammate's", async () => {
    await post("/new", { kind: "explainer", brief: "Mine" });
    const cookie = await rai();
    await post("/new", { kind: "explainer", brief: "Theirs" }, team, cookie);
    await post("/topics/add", { title: "Theirs too" }, team, cookie);
    await engine("/api/topics", { topics: [{ profile: "geography", title: "From trends" }] });
    const rows = (await env.DB.prepare("SELECT title, asked_by FROM topics ORDER BY id").all<any>()).results;
    expect(rows.map((r) => [r.title, r.asked_by])).toEqual([["Mine", ""], ["Theirs", "invite:rai"], ["Theirs too", "invite:rai"], ["From trends", null]]);
    await post(`/topics/${(await env.DB.prepare("SELECT id FROM topics WHERE title = 'From trends'").first<any>()).id}/approve`, {}, team, cookie);
    expect((await env.DB.prepare("SELECT asked_by FROM topics WHERE title = 'From trends'").first<any>()).asked_by).toBe("invite:rai");
  });
});
