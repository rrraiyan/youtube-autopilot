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
const engine = (p: string, body?: unknown, person = "", e: any = env, key = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${key}`, ...(person ? { "X-Person": person } : {}) }, body: body === undefined ? undefined : JSON.stringify(body) }), e);
const acts = async (ref: string) => (await env.DB.prepare("SELECT kind, text FROM activity WHERE ref = ? ORDER BY id").bind(ref).all<any>()).results;

beforeEach(async () => {
  for (const t of ["episodes", "shorts", "activity", "channels", "invites", "topics", "videos", "posts", "engine_status", "allowance", "episode_comments"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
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
    expect((await acts(`t:${id}`)).filter((a) => a.kind === "step").map((a) => a.text)).toEqual([expect.stringContaining("Explainer saved, first in line."), "Finding and reading sources.", "Recording the reels.", "It finished, but something needs a look before you approve it."]);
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
    const list = async (person?: string) => Object.fromEntries((await (await engine("/api/episodes", undefined, person)).json<any>()).episodes.map((e: any) => [e.id, e.status]));
    expect(await list()).toEqual({ [id]: "held", [mine]: "queued" });
    expect((await (await engine("/api/shows")).json<any>()).shows.find((s: any) => s.slug === "s1").ideas_wanted).toBe(0);
    expect(await text(`/episodes/${id}`, team, rai)).toContain("It waits until Rai&#39;s keys are added");
    // the shared project's run for Rai, which has Rai's keys
    const key = "rai";
    expect(await list(key)).toEqual({ [id]: "queued", [mine]: "held" });
    expect((await (await engine("/api/episodes", undefined, key)).json<any>()).runner).toBe("invite:Rai");
    expect((await engine(`/api/episodes/${id}`, { status: "running" }, key)).status).toBe(200);
    expect((await engine(`/api/episodes/${mine}`, { status: "running" }, key)).status).toBe(403);
    expect((await engine("/api/shows/s1", { status: "failed" }, key)).status).toBe(403);
    expect(await text(`/episodes/${id}`, team, rai)).not.toContain("keys are added");
    expect((await engine("/api/episodes", undefined, key, env, "wrong-token")).status).toBe(401);
    // who asks for Continue pays for it
    await engine(`/api/episodes/${mine}`, { status: "failed" });
    await post(`/episodes/${mine}/continue`, {}, team, rai);
    expect((await (await engine(`/api/episodes/${mine}`)).json<any>()).resume).toBe(0);
    // switching the link off stops the engine too
    await post("/team/revoke", { id: String((await env.DB.prepare("SELECT id FROM invites").first<any>()).id) }, team, await owning());
    expect((await engine("/api/episodes", undefined, key)).status).toBe(403);
  });

  it("starts the shared project for a teammate, on that person's keys, and never asks for a fork", async () => {
    const rai = await invite("Rai"), call = vi.fn(async (_: string, __: any) => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", call);
    const on = { ...team, GITHUB_TOKEN: "gh", GITHUB_REPO: "owner/repo" };
    expect(to(await post("/new", { kind: "story", show: "s1", brief: "A robot vacuum" }, on, rai))).toContain("The cloud is starting");
    expect(call.mock.calls[0][0]).toContain("/workflows/shows-engine.yml/dispatches");
    await post("/new", { kind: "explainer", brief: "Tides" }, on, rai);
    expect(JSON.parse(call.mock.calls[1][1].body).inputs.person).toBe("rai");
    await post("/new", { kind: "explainer", brief: "Maps" }, on, await owning());
    expect(JSON.parse(call.mock.calls[2][1].body).inputs.person).toBe("owner");
    const page = await text("/team", on, rai);
    expect(page).toContain("GEMINI_API_KEY_RAI");
    expect(page).not.toMatch(/fork|your copy/i);
  });

  it("keeps names apart, so nobody can pass for the owner or for someone else", async () => {
    await invite("Rai");
    for (const name of ["owner", "Owner", "rai"]) expect(await (await post("/team/invite", { name }, team, await owning())).text()).toContain("That name is taken");
  });
});

describe("the Activity page", () => {
  const rai = async () => {
    const own = (await sessionCookie(team, new URL(L))).split(";")[0];
    const link = /\/join\/[\w-]+/.exec(await (await post("/team/invite", { name: "Rai" }, team, own)).text())![0];
    return { own, rai: (await get(link, team)).headers.get("set-cookie")!.split(";")[0] };
  };
  /** The page as words, one entry per line, newest first. */
  const feed = async (cookie: string, q = "") => [...(await text(`/activity${q}`, team, cookie)).matchAll(/<div class="item">(.*?)<\/div><\/div>/gs)].map((m) => m[1].replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim());

  it("lists starts, steps, comments and approvals of both lines with who did them, newest first", async () => {
    const c = await rai(), id = await start(team, c.rai);
    await engine(`/api/episodes/${id}`, { status: "running", stage: "logic" }, "rai");
    await post(`/episodes/${id}/comment`, { text: "Make the vacuum shy" }, team, c.own);
    await engine(`/api/episodes/${id}`, { status: "failed", stage: "render", detail: "render: failed" }, "rai");
    await post(`/episodes/${id}/continue`, {}, team, c.own);
    await post("/new", { kind: "explainer", brief: "Tides" }, team, c.rai);
    const all = await feed(c.own);
    expect(all).toHaveLength(6);
    expect(all[0]).toMatch(/Tides.*Rai · Explainer/);
    expect(all[1]).toMatch(/Asked it to continue\..*Owner · Show one/);
    expect(all[2]).toMatch(/Went wrong/);
    expect(all[3]).toMatch(/Make the vacuum shy.*Owner/);
    expect(all[4]).toMatch(/The cloud, for Rai/);
    expect(all[5]).toMatch(/A robot vacuum.*Rai · Show one/);
    expect((await feed(c.own, "?line=explainers")).join()).not.toContain("vacuum");
    expect((await feed(c.own, "?line=shows")).join()).not.toContain("Tides");
    expect(await text("/", team, c.own)).toContain('href="/activity"');
  });

  it("keeps every decision and every post, and says who on the item's own page too", async () => {
    const c = await rai();
    const topic = Number((await env.DB.prepare("INSERT INTO topics (profile, title, source, created_at) VALUES ('science','Tides','trend','x')").run()).meta.last_row_id);
    await post(`/topics/${topic}/approve`, {}, team, c.rai);
    const { id: video } = await (await engine("/api/videos", { topic_id: topic, profile: "science" })).json<any>();
    await engine(`/api/videos/${video}`, { status: "awaiting_approval", issues: [] });
    await post(`/videos/${video}/reject`, { note: "Too long" }, team, c.own);
    expect(await text(`/videos/${video}`, team, c.rai)).toMatch(/Rejected the video\. Too long.*?owner · /s);
    const id = await start(team, c.own);
    await env.DB.prepare("INSERT INTO posts (id, show, episode, n, type, slot_at, status, created_at, updated_at) VALUES (1,'s1',?,0,'video','2030-01-01T14:00:00.000Z','uploading','','')").bind(id).run();
    await engine("/api/posts/1", { status: "failed", error: "Quota" });
    await engine("/api/runs/trends", { status: "failed", detail: "Gemini was busy" });
    const all = (await feed(c.own)).join("\n");
    for (const words of [/Approved the topic\..*Rai/, /Rejected the video\. Too long.*Owner/, /Went wrong Full episode didn't upload\. Quota/, /Looking for new topics Went wrong Gemini was busy/]) expect(all.replace(/&#39;/g, "'")).toMatch(words);
    // the learning step still gets the plain decisions it had
    expect((await env.DB.prepare("SELECT note FROM decisions WHERE kind = 'video'").first<any>()).note).toBe("Too long");
  });

  it("goes back page by page to the first entry", async () => {
    await env.DB.batch(Array.from({ length: 130 }, (_, i) => env.DB.prepare("INSERT INTO activity (ref, kind, author, text, created_at) VALUES ('s:s1','step','owner',?,'2026-12-01T00:00:00.000Z')").bind(`n${i}.`)));
    const c = await rai(), one = await feed(c.own), two = await feed(c.own, "?page=2");
    expect([one.length, two.length]).toEqual([100, 30]);
    expect(new Set([...one, ...two]).size).toBe(130);
    expect(await text("/activity", team, c.own)).toContain("/activity?page=2");
    expect(await text("/activity?page=2", team, c.own)).not.toContain("page=3");
    expect((await get("/activity?page=x&line=zz", team, c.own)).status).toBe(200);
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

describe("the free allowance", () => {
  const at = (mins: number) => new Date(Date.now() + mins * 60_000).toISOString();
  const voice = (used: number, mins = 60) => [{ label: "Voice requests", used, limit: 10, resets: at(mins) }];
  const invite = (name: string, seen = "x") => env.DB.prepare("INSERT INTO invites (name, key_hash, created_at, engine_seen) VALUES (?, ?, 'x', ?)").bind(name, name, seen).run();
  /** Each person's card as words. */
  const cards = async () => Object.fromEntries((await text("/")).split("Free allowance today")[1].split("</main>")[0].split('<div class="card"><h3>').slice(1).map((c) => c.split("</h3>")).map(([name, rest]) => [name, rest.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim()]));

  it("adds up each person's shows and explainers, and never mixes two people", async () => {
    await invite("Rai");
    await engine("/api/engine", { detail: "cloud", usage: voice(2) });
    await engine("/api/engine", { detail: "cloud", usage: voice(3) }, "rai");
    await engine("/api/engine", { run: 7, usage: voice(1) }, "rai");
    await engine("/api/engine", { run: 7, usage: voice(4) }, "rai"); // the same explainer, further on
    const c = await cards();
    expect(c.Owner).toContain("8 of about 10 left");
    expect(c.Rai).toContain("3 of about 10 left");
  });

  it("starts fresh after the reset, whichever of the two ran last", async () => {
    await engine("/api/engine", { usage: voice(9, -60) });
    await engine("/api/engine", { run: 1, usage: voice(2) });
    expect((await cards()).Owner).toContain("8 of about 10 left");
    await engine("/api/engine", { run: 1, usage: voice(2, -60) });
    expect((await cards()).Owner).toContain("10 of about 10 left");
  });

  it("never goes below nothing left", async () => {
    await engine("/api/engine", { usage: voice(8) });
    await engine("/api/engine", { run: 1, usage: voice(8) });
    expect((await cards()).Owner).toContain("0 of about 10 left");
  });

  it("lists people whose keys are connected, not those who only watch or were switched off", async () => {
    for (const [n, seen] of [["Rai", "x"], ["Watcher", ""], ["Gone", "x"]]) await invite(n, seen);
    await engine("/api/engine", { usage: voice(1) }, "gone");
    await env.DB.prepare("UPDATE invites SET revoked = 1 WHERE name = 'Gone'").run();
    await engine("/api/engine", { usage: voice(1) });
    const c = await cards();
    expect(Object.keys(c)).toEqual(["Owner", "Rai"]);
    expect(c.Rai).toBe("Nothing used yet.");
  });

  it("an explainer or a teammate's run does not say that the owner's cloud is working", async () => {
    await invite("Rai");
    await engine("/api/engine", { run: 1, usage: voice(1) });
    await engine("/api/engine", { detail: "cloud", usage: voice(1) }, "rai");
    expect(await text("/")).toContain("The cloud is ready.");
  });
});
