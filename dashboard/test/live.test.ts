import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { APP_JS } from "../src/client";
import { lock, unlock } from "../src/channels";
import { sessionCookie } from "../src/password";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const team: any = { ...env, GITHUB_TOKEN: "", DASHBOARD_PASSWORD: "correct horse", SESSION_SECRET: "s".repeat(40) };
const yt: any = { ...owner, SESSION_SECRET: "s".repeat(40), YOUTUBE_CLIENT_ID: "cid", YOUTUBE_CLIENT_SECRET: "csecret" };
const get = async (p: string, e = owner, cookie = "") => (await worker.fetch(new Request(`${L}${p}`, { headers: { Cookie: cookie } }), e));
const text = async (p: string, e = owner, cookie = "") => (await get(p, e, cookie)).text();
const post = async (p: string, form: Record<string, string> = {}, e = owner, cookie = "") =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L, Cookie: cookie }, body: new URLSearchParams(form) }), e);
const to = (r: Response) => decodeURIComponent(r.headers.get("location") ?? "");
const engine = (p: string, body?: unknown, key = "engine-secret-token", e: any = env) =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${key}` }, body: body === undefined ? undefined : JSON.stringify(body) }), e);
const acts = async (ref: string) => (await env.DB.prepare("SELECT kind, text FROM activity WHERE ref = ? ORDER BY id").bind(ref).all<any>()).results;

beforeEach(async () => {
  for (const t of ["episodes", "shorts", "activity", "channels", "invites", "topics", "videos", "posts", "engine_status", "episode_comments"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
  await engine("/api/shows/s1", { name: "Show one", status: "ready" });
  await env.DB.prepare("UPDATE shows SET ideas_wanted = 0").run();
});
afterEach(() => vi.unstubAllGlobals());

const start = async (e = owner, cookie = "") => to(await post("/new", { kind: "story", show: "s1", brief: "A robot vacuum" }, e, cookie)).split("?")[0].split("/").pop()!;

describe("following an episode", () => {
  it("shows each step as the engine reports it, and keeps looking until it is done", async () => {
    const id = await start();
    expect(await text(`/episodes/${id}`)).toContain("In line. The cloud hasn&#39;t started on it yet.");
    await engine(`/api/episodes/${id}`, { status: "running", stage: "script", detail: "Picked up by the cloud." });
    await engine(`/api/episodes/${id}`, { status: "running", stage: "voices", detail: "voices: started" });
    await engine(`/api/episodes/${id}`, { status: "running", stage: "render", detail: "render: drawing scene 2 of 4" });
    await engine(`/api/episodes/${id}`, { detail: "render: drawing scene 3 of 4" });
    const html = await text(`/episodes/${id}`);
    expect(html).toContain('data-poll="8"');
    expect(html).toContain("Drawing scene 3 of 4.");
    expect(html).toContain('class="rick" style="left:90.0%"');
    expect((await acts(`e:${id}`)).filter((a) => a.kind === "step")).toHaveLength(4); // sent, script, voices, drawing: not every scene
    await engine(`/api/episodes/${id}`, { stage: "done", status: "awaiting_approval" });
    expect(await text(`/episodes/${id}`)).not.toContain("data-poll");
    expect((await acts(`e:${id}`)).at(-1).text).toBe("It's ready to watch.");
  });

  it("follows a new show too", async () => {
    const at = to(await post("/projects/new", { name: "Night bus", genre: "horror", premise: "A bus that never stops" })).split("?")[0];
    expect(await text(at)).toContain("In line. The cloud hasn&#39;t started on it yet.");
    await engine("/api/shows/night-bus", { status: "painting", detail: "Painting every character and place." });
    const html = await text(at);
    expect(html).toContain('data-poll="8"');
    expect(html).toContain("The show is written. Painting the cast and places.");
    expect(await text("/")).toContain("Step 3 of 4.");
  });
});

describe("comments", () => {
  it("are answered with the real state, and reach the writers before they start", async () => {
    const id = await start();
    await post(`/episodes/${id}/comment`, { text: "Make the cat talk" });
    await post(`/episodes/${id}/comment`, { text: "when is it done?" });
    const brief = (await env.DB.prepare("SELECT brief FROM episodes WHERE id = ?").bind(id).first<any>()).brief;
    expect(brief).toBe("A robot vacuum\n\nAlso, from owner: Make the cat talk"); // a question is not a story note
    const replies = (await acts(`e:${id}`)).filter((a) => a.kind === "reply");
    expect(replies[0].text).toMatch(/^Added to the idea.*It's in line/);
    expect(replies[1].text).toMatch(/^It's in line and hasn't been started\./);
    await engine(`/api/episodes/${id}`, { status: "running", stage: "logic" });
    await post(`/episodes/${id}/comment`, { text: "Funnier please" });
    expect((await acts(`e:${id}`)).at(-1).text).toMatch(/^Noted\. .*doesn't change this episode\. It's on step 3 of 6, check\./);
    expect((await env.DB.prepare("SELECT brief FROM episodes WHERE id = ?").bind(id).first<any>()).brief).toBe(brief);
  });

  it("are escaped", async () => {
    const id = await start();
    await post(`/episodes/${id}/comment`, { text: "<img src=x onerror=alert(1)>" });
    expect(await text(`/episodes/${id}`)).not.toContain("<img src=x");
  });
});

describe("explainers", () => {
  it("can be followed from the tap on Start to the video", async () => {
    const at = to(await post("/new", { kind: "explainer", brief: "Black holes" })).split("?")[0], id = Number(at.split("/").pop());
    expect(at).toMatch(/^\/topics\/\d+$/);
    expect(await text(at)).toContain("made on Monday at 12:00");
    expect(await text("/")).toContain(`href="${at}"`);
    await post(`${at}/comment`, { text: "Mention Sagittarius A" });
    expect((await env.DB.prepare("SELECT note FROM topics WHERE id = ?").bind(id).first<any>()).note).toBe("Mention Sagittarius A");
    const { id: video } = await (await engine("/api/videos", { topic_id: id, profile: "science" })).json<any>();
    expect(to(await get(at))).toBe(`/videos/${video}`);
    for (const progress of ["Research: planning the questions", "Research: reading the sources", "Reels: voicing 4 reels"]) await engine(`/api/videos/${video}`, { metadata: { title: "Black holes", progress } });
    expect(await text(`/videos/${video}`)).toContain("Recording the reels.");
    await engine(`/api/videos/${video}`, { status: "needs_attention", issues: [{ check: "x", detail: "y" }] });
    expect((await acts(`t:${id}`)).filter((a) => a.kind === "step").map((a) => a.text)).toEqual(["Finding and reading sources.", "Recording the reels.", "It finished, but something needs a look before you approve it."]);
  });
});

describe("the page script", () => {
  it("is our own file, the only script allowed, and valid", async () => {
    const r = await get("/");
    expect(r.headers.get("content-security-policy")).toContain("script-src 'self';");
    expect(r.headers.get("content-security-policy")).not.toMatch(/script-src[^;]*unsafe/);
    expect((await r.text()).match(/<script/g)).toHaveLength(1);
    expect((await get("/app.js")).headers.get("content-type")).toContain("text/javascript");
    expect(APP_JS).not.toContain("</script");
  });
});

describe("whose Claude does the work", () => {
  const invite = async (name: string) => {
    const link = /\/join\/[\w-]+/.exec(await (await post("/team/invite", { name }, team, await owning())).text())![0];
    return (await get(link, team)).headers.get("set-cookie")!.split(";")[0];
  };
  const owning = async () => (await sessionCookie(team, new URL(L))).split(";")[0];

  it("never gives a teammate's work to the owner's engine", async () => {
    const rai = await invite("Rai"), id = await start(team, rai), mine = await start(team, await owning());
    await post("/projects/s1/ideas", {}, team, rai);
    const list = async (key?: string) => Object.fromEntries((await (await engine("/api/episodes", undefined, key)).json<any>()).episodes.map((e: any) => [e.id, e.status]));
    expect(await list()).toEqual({ [id]: "held", [mine]: "queued" });
    expect((await (await engine("/api/shows")).json<any>()).shows.find((s: any) => s.slug === "s1").ideas_wanted).toBe(0);
    expect(await text(`/episodes/${id}`, team, rai)).toContain("It waits until Rai connects their own Claude");
    // Rai's own engine
    const key = /te_[\w-]+/.exec(await (await post("/team/engine", {}, team, rai)).text())![0];
    expect(await list(key)).toEqual({ [id]: "queued", [mine]: "held" });
    expect((await engine(`/api/episodes/${id}`, { status: "running" }, key)).status).toBe(200);
    expect((await engine(`/api/episodes/${mine}`, { status: "running" }, key)).status).toBe(403);
    expect((await engine("/api/shows/s1", { status: "failed" }, key)).status).toBe(403);
    for (const p of ["/api/youtube", "/api/posts", "/api/state"]) expect((await engine(p, undefined, key)).status, p).toBe(401);
    // who asks for Continue pays for it
    await engine(`/api/episodes/${mine}`, { status: "failed" });
    await post(`/episodes/${mine}/continue`, {}, team, rai);
    expect((await (await engine(`/api/episodes/${mine}`)).json<any>()).resume).toBe(0);
    // switching the link off stops the engine too
    await post("/team/revoke", { id: String((await env.DB.prepare("SELECT id FROM invites").first<any>()).id) }, team, await owning());
    expect((await engine("/api/episodes", undefined, key)).status).toBe(401);
  });

  it("keeps names apart, so nobody can pass for the owner or for someone else", async () => {
    await invite("Rai");
    for (const name of ["owner", "Owner", "rai"]) expect(await (await post("/team/invite", { name }, team, await owning())).text()).toContain("That name is taken");
  });
});

describe("YouTube channels", () => {
  const google = (scope: string, channel = "UCaaaaaaaa", title = "First") => vi.stubGlobal("fetch", vi.fn(async (u: any, o: any) => {
    const url = String(u);
    if (url.includes("oauth2.googleapis.com")) return Response.json(String(o.body).includes("refresh_token=gone") ? { error: "invalid_grant" } : { access_token: "hour", refresh_token: "lasting", scope }, { status: String(o.body).includes("refresh_token=gone") ? 400 : 200 });
    return Response.json({ items: [{ id: channel, snippet: { title, customUrl: "@x" } }] });
  }));
  const ALL = ["youtube.upload", "youtube.readonly", "yt-analytics.readonly"].map((s) => `https://www.googleapis.com/auth/${s}`).join(" ");
  const connect = async () => {
    const r = await get("/channels/connect", yt), state = new URL(r.headers.get("location")!).searchParams.get("state");
    return to(await get(`/channels/callback?code=c&state=${state}`, yt, r.headers.get("set-cookie")!.split(";")[0]));
  };

  it("connects any number, keeps the permission locked, and gives the engine an hour's pass", async () => {
    for (const [id, name] of [["UCaaaaaaaa", "First"], ["UCbbbbbbbb", "Second"], ["UCcccccccc", "Third"]]) { google(ALL, id, name); expect(await connect()).toContain(`${name} is connected`); }
    const rows = (await env.DB.prepare("SELECT * FROM channels").all<any>()).results;
    expect(rows).toHaveLength(3);
    expect(JSON.stringify(rows)).not.toContain("lasting");
    expect(await text("/channels", yt)).not.toContain("lasting");
    expect(await (await engine("/api/youtube", undefined, undefined, yt)).json()).toEqual({ shows: [] }); // connecting alone posts nothing
    await post("/channels/use", { show: "s1", channel: "UCbbbbbbbb" }, yt);
    expect(await (await engine("/api/youtube", undefined, undefined, yt)).json()).toEqual({ shows: ["s1"] });
    expect(await (await engine("/api/youtube/s1/pass", {}, undefined, yt)).json()).toEqual({ access_token: "hour" });
    expect(await text("/projects/s1", yt)).toContain("Second ✓");
    await post("/channels/UCbbbbbbbb/disconnect", {}, yt);
    expect((await engine("/api/youtube/s1/pass", {}, undefined, yt)).status).toBe(404);
  });

  it("refuses a missing permission, a foreign sign-in and a permission that ended", async () => {
    google(ALL.split(" ")[1]);
    expect(await connect()).toContain("left unticked");
    google(ALL);
    expect(to(await get("/channels/callback?code=c&state=aaaaaaaaaaaaaaaaaaaaaaaa", yt))).toContain("Try again");
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM channels").first<any>()).n).toBe(0);
    await connect();
    await post("/channels/use", { show: "s1", channel: "UCaaaaaaaa" }, yt);
    await env.DB.prepare("UPDATE channels SET token = ?").bind(await lock(yt, "UCaaaaaaaa", "gone")).run();
    expect(await (await engine("/api/youtube/s1/pass", {}, undefined, yt)).json()).toMatchObject({ problem: expect.stringContaining("Connect the channel again") });
    expect(await text("/channels", yt)).toContain("Needs connecting again");
    expect(await unlock(yt, "UCother", await lock(yt, "UCaaaaaaaa", "x"))).toBeNull();
  });
});
