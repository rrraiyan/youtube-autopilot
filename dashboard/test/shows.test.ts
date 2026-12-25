import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";
import { slugify } from "../src/shows";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string, data: Record<string, string>) =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (p: string, body?: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }), env);
const PIC = "data:image/jpeg;base64,/9j/4AAQSkZJRg==";

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM shows").run();
  await env.DB.prepare("DELETE FROM show_media").run();
  await env.DB.prepare("DELETE FROM episodes").run();
});

describe("shows", () => {
  it("lists series projects and Raiyan's explainers as a project; old /shows links redirect", async () => {
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, created_at, updated_at, kind) VALUES ('explainers','Explainers','explainer','ready','x','x','explainers')").run();
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    const html = await get("/projects");
    expect(html).toContain("Night Guard");
    expect(html.indexOf("Night Guard")).toBeLessThan(html.indexOf("Explainers</h2>"));
    expect(html).toContain('href="/projects/explainers"');
    expect(await get("/projects/explainers")).toContain('href="/topics"');
    const old = await worker.fetch(new Request(`${L}/shows/night-guard`), owner);
    expect([old.status, old.headers.get("location")]).toEqual([301, "/projects/night-guard"]);
  });

  it("settings save name, look, channel and posting slots, and flag the PC only for show changes", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready", look: "ink" });
    await post("/projects/night-guard/settings", { name: "Night Guard", look: "ink", language: "bangla", youtube: "@ng",
      days0: "daily", time0: "13:00", type0: "short", days1: "fri", time1: "25:00", type1: "video", days2: "", time2: "", type2: "short" });
    let s: any = await env.DB.prepare("SELECT * FROM shows WHERE slug = 'night-guard'").first();
    expect([s.youtube, s.settings_dirty, JSON.parse(s.slots)]).toEqual(["@ng", 0, [{ days: "daily", time: "13:00", type: "short" }]]);
    expect(await get("/projects/night-guard")).toContain("Every day at 13:00: a Short");
    await post("/projects/night-guard/settings", { name: "Night Guard", look: "watercolour", language: "bangla" });
    s = await env.DB.prepare("SELECT * FROM shows WHERE slug = 'night-guard'").first();
    expect([s.look, s.settings_dirty]).toEqual(["watercolour", 1]);
    await engine("/api/shows/night-guard", { settings_taken: true });
    expect((await env.DB.prepare("SELECT settings_dirty FROM shows").first<any>()).settings_dirty).toBe(0);
  });

  it("the explainers project is not offered as a show for episodes", async () => {
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, created_at, updated_at, kind) VALUES ('explainers','Explainers','explainer','ready','x','x','explainers')").run();
    expect(await get("/new")).not.toContain('value="explainers"');
    await post("/new", { kind: "story", show: "explainers", brief: "x" });
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM episodes").first<any>()).n).toBe(0);
  });

  it("creates a show queued for the PC with everything the owner wrote", async () => {
    const res = await post("/projects/new", { name: "Night Guard!", genre: "horror", language: "english", premise: "A guard hears machines.", characters: "Rafi, guard" });
    expect(res.headers.get("location")).toContain("/projects/night-guard");
    const s: any = await env.DB.prepare("SELECT * FROM shows").first();
    expect([s.slug, s.genre, s.language, s.status, s.characters]).toEqual(["night-guard", "horror", "english", "queued", "Rafi, guard"]);
    await post("/projects/new", { name: "Night Guard", genre: "horror", premise: "again" });
    expect((await env.DB.prepare("SELECT slug FROM shows WHERE premise = 'again'").first<any>()).slug).toBe("night-guard-2");
    expect(((await (await engine("/api/shows")).json()) as any).shows.length).toBe(2);
  });

  it("refuses a show without a name, story or real genre", async () => {
    await post("/projects/new", { name: "", genre: "horror", premise: "x" });
    await post("/projects/new", { name: "x", genre: "opera", premise: "x" });
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM shows").first<any>()).n).toBe(0);
  });

  it("engine updates status and sends pictures that the show page shows", async () => {
    await post("/projects/new", { name: "Night Guard", genre: "horror", premise: "p" });
    expect((await engine("/api/shows/night-guard", { status: "ready", detail: "done" })).status).toBe(200);
    expect((await engine("/api/shows/night-guard/media", { kind: "character", name: "rafi", data: PIC })).status).toBe(200);
    expect((await engine("/api/shows/night-guard/media", { kind: "character", name: "x", data: "javascript:alert(1)" })).status).toBe(400);
    expect((await engine("/api/shows/night-guard", { status: "dancing" })).status).toBe(400);
    expect((await engine("/api/shows/night-guard", { status: "ready" }, "wrong")).status).toBe(401);
    const html = await get("/projects/night-guard");
    expect(html).toContain('src="/projects/night-guard/art/character/');
    expect(html).toContain("Start episode");
  });

  it("an episode of a ready show is queued under that show; unready shows are refused", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    await engine("/api/shows/later", { name: "Later", genre: "drama", status: "painting" });
    await post("/new", { kind: "story", show: "night-guard", brief: "The machines start at 2am" });
    await post("/new", { kind: "story", show: "later", brief: "x" });
    const rows = (await env.DB.prepare("SELECT series FROM episodes").all<any>()).results;
    expect(rows.map((r) => r.series)).toEqual(["night-guard"]);
  });

  it("slugs are plain", () => {
    expect(slugify("সাতটার Meeting: Part 2!")).toBe("meeting-part-2");
    expect(slugify("!!!")).toBe("show");
  });
});

describe("episodes on a show: statuses, comments, next ideas", () => {
  beforeEach(async () => {
    await env.DB.prepare("DELETE FROM episode_comments").run();
    await env.DB.prepare("DELETE FROM show_ideas").run();
  });

  it("a show that becomes ready asks for ideas; the engine sends them; the page shows them", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    expect((await env.DB.prepare("SELECT ideas_wanted FROM shows").first<any>()).ideas_wanted).toBe(1);
    expect((await engine("/api/shows/night-guard/ideas", { ideas: [{ title: "The 2am shift", pitch: "Machines start.", why: "builds on ep 1" }] })).status).toBe(200);
    expect((await engine("/api/shows/night-guard/ideas", { ideas: [] })).status).toBe(400);
    expect((await env.DB.prepare("SELECT ideas_wanted FROM shows").first<any>()).ideas_wanted).toBe(0);
    const html = await get("/projects/night-guard");
    expect(html).toContain("The 2am shift");
    expect(html).toContain("Start this episode");
  });

  it("starting an idea queues an episode under the show; dismissing hides it; asking again flags the PC", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    await engine("/api/shows/night-guard/ideas", { ideas: [{ title: "A", pitch: "aa" }, { title: "B", pitch: "bb" }] });
    const [a, b] = (await env.DB.prepare("SELECT id FROM show_ideas ORDER BY id").all<any>()).results;
    const res = await post(`/projects/night-guard/ideas/${a.id}/start`, {});
    expect(res.headers.get("location")).toContain("/episodes/s");
    const ep: any = await env.DB.prepare("SELECT series, brief, status FROM episodes").first();
    expect([ep.series, ep.brief, ep.status]).toEqual(["night-guard", "A\naa", "queued"]);
    await post(`/projects/night-guard/ideas/${b.id}/dismiss`, {});
    expect((await env.DB.prepare("SELECT status FROM show_ideas ORDER BY id").all<any>()).results.map((r) => r.status)).toEqual(["used", "dismissed"]);
    await env.DB.prepare("UPDATE shows SET ideas_wanted = 0").run();
    await post("/projects/night-guard/ideas", {});
    expect((await env.DB.prepare("SELECT ideas_wanted FROM shows").first<any>()).ideas_wanted).toBe(1);
  });

  it("comments are added, shown, and sent to the engine with the show's story so far", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    await post("/new", { kind: "story", show: "night-guard", brief: "The machines start" });
    const id = (await env.DB.prepare("SELECT id FROM episodes").first<any>()).id;
    await post(`/episodes/${id}/comment`, { text: "Too slow in the middle <b>" });
    await post(`/episodes/${id}/comment`, { text: "" });
    const page = await get(`/episodes/${id}`);
    expect(page).toContain("Too slow in the middle &lt;b&gt;");
    expect(await get("/projects/night-guard")).toContain("1 comment");
    const ctx: any = await (await engine("/api/shows/night-guard/context")).json();
    expect(ctx.episodes[0].comments).toEqual([{ author: "owner", text: "Too slow in the middle <b>" }]);
  });

  it("approving an episode asks for fresh ideas for its show", async () => {
    await engine("/api/shows/night-guard", { name: "Night Guard", genre: "horror", status: "ready" });
    await env.DB.prepare("UPDATE shows SET ideas_wanted = 0").run();
    await post("/new", { kind: "story", show: "night-guard", brief: "x" });
    const id = (await env.DB.prepare("SELECT id FROM episodes").first<any>()).id;
    await post(`/episodes/${id}/approve`, {});
    expect((await env.DB.prepare("SELECT ideas_wanted FROM shows").first<any>()).ideas_wanted).toBe(1);
  });
});
