import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const cloud: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "t", GITHUB_REPO: "o/r" }, noButton: any = { ...cloud, GITHUB_TOKEN: "" };
const get = async (p: string, e = cloud) => (await worker.fetch(new Request(`${L}${p}`), e)).text();
const ago = (mins: number) => new Date(Date.now() - mins * 60_000).toISOString();
const run = (sql: string, ...v: unknown[]) => env.DB.prepare(sql).bind(...v).run();
const episode = (id: string, status: string, mins: number, by = "", detail = "") => run("INSERT INTO episodes (id, title, stage, status, detail, run_by, created_at, updated_at) VALUES (?, ?, 'voices', ?, ?, ?, '', ?)", id, id, status, detail, by, ago(mins));
const signal = (person: string, source: string, mins: number) => run("INSERT OR REPLACE INTO allowance VALUES (?, ?, '[]', ?)", person, source, ago(mins));
const RAI = "invite:Rai";
/** An explainer that was asked for `asked` minutes ago. */
const topic = async (title: string, asked: number, author = "owner") => {
  const id = Number((await run("INSERT INTO topics (profile, title, source, status, priority, created_at) VALUES ('geography', ?, 'manual', 'approved', 1, ?)", title, ago(asked))).meta.last_row_id);
  await run("INSERT INTO activity (ref, kind, author, text, created_at) VALUES (?, 'step', ?, 'Explainer started.', ?)", `t:${id}`, author, ago(asked));
  return id;
};
const making = async (title: string, mins: number) => {
  const t = await topic(title, 600);
  await run("UPDATE topics SET status = 'making' WHERE id = ?", t);
  return Number((await run("INSERT INTO videos (topic_id, profile, status, metadata, created_at, updated_at) VALUES (?, 'geography', 'making', ?, ?, ?)", t, JSON.stringify({ title }), ago(600), ago(mins))).meta.last_row_id);
};
/** The dashboard's own answer to a comment. */
const ask = async (path: string) => {
  await worker.fetch(new Request(`${L}${path}`, { method: "POST", headers: { Origin: L, "content-type": "application/x-www-form-urlencoded" }, body: "text=When+is+it+ready%3F" }), cloud);
  return (await env.DB.prepare("SELECT text FROM activity WHERE kind = 'reply' ORDER BY id DESC LIMIT 1").first<{ text: string }>())?.text ?? "";
};
/** Titles under "Needs a hand", and the words there. */
const hand = async (e = cloud) => {
  const part = (await get("/", e)).split("<h2>Needs a hand</h2>")[1]?.split('<h2 id="making">')[0] ?? "";
  return { titles: [...part.matchAll(/<h3><a [^>]*>([^<]+)<\/a>/g)].map((m) => m[1]), text: part.replace(/<[^>]+>/g, " ").replace(/&#39;/g, "'").replace(/\s+/g, " ") };
};

beforeEach(async () => {
  for (const t of ["episodes", "engine_status", "allowance", "activity", "invites"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
  await run("INSERT INTO invites (name, key_hash, created_at, engine_seen) VALUES ('Rai', 'h', 'x', ?)", ago(1));
});

describe("work that has gone quiet", () => {
  it("warns about a teammate's episode after 15 minutes without a signal, and stops when the signal is back", async () => {
    await episode("Bus", "running", 40, RAI);
    await signal(RAI, "shows", 14);
    expect((await hand()).titles).toEqual([]);
    await signal(RAI, "shows", 16);
    const h = await hand();
    expect(h.titles).toEqual(["Bus"]);
    expect(h.text).toMatch(/No signal .*Last heard from .*, Dhaka time\. It may have stopped\./);
    expect(await get("/episodes/Bus")).toContain("Last heard from");
    await signal(RAI, "shows", 0);
    expect((await hand()).titles).toEqual([]);
    expect(await get("/episodes/Bus")).not.toContain("No signal");
  });

  it("goes by that person's own signal: neither the owner's cloud nor their explainer covers for it", async () => {
    await episode("Bus", "running", 40, RAI);
    await run("INSERT INTO engine_status (id, seen_at, detail) VALUES (1, ?, 'cloud')", ago(0));
    await signal(RAI, "run:5", 0);
    await episode("Mine", "running", 40);
    expect((await hand()).titles).toEqual(["Bus"]);
  });

  it("covers the owner's episodes and a show being set up", async () => {
    await run("INSERT INTO engine_status (id, seen_at, detail) VALUES (1, ?, 'cloud')", ago(20));
    await episode("Mine", "running", 40);
    await run("INSERT INTO shows (slug, name, genre, status, detail, created_at, updated_at) VALUES ('ng', 'Night Guard', 'horror', 'painting', 'Painting.', '', ?)", ago(40));
    expect((await hand()).titles).toEqual(["Mine", "Night Guard"]);
    expect(await get("/projects/ng")).toContain("Last heard from");
    expect(await ask("/projects/ng/comment")).toContain("Last heard from");
    await run("UPDATE shows SET detail = 'Waiting for the free painting allowance. It continues by itself.' WHERE slug = 'ng'");
    expect((await hand()).titles).toEqual(["Mine"]);
  });

  it("leaves paused work alone", async () => {
    await episode("Paused", "waiting", 600, RAI, "Waiting for a free daily allowance (voices reset at 14:00 Dhaka time). It continues by itself.");
    expect((await hand()).titles).toEqual([]);
  });

  it("follows each explainer by its own signal, however long one step takes", async () => {
    const a = await making("Tides", 90), b = await making("Maps", 90);
    await signal("", `run:${a}`, 1);
    await signal("", `run:${b}`, 20);
    expect((await hand()).titles).toEqual(["Maps"]);
    expect(await get(`/videos/${b}`)).toMatch(/>No signal<[^]*Last heard from/);
    expect(await ask(`/topics/${(await env.DB.prepare("SELECT topic_id FROM videos WHERE id = ?").bind(b).first<any>()).topic_id}/comment`)).toContain("Last heard from");
    expect(await get(`/videos/${a}`)).not.toContain("Last heard from");
  });

  it("gives an explainer that never sent a signal the full length of a job", async () => {
    await making("Tides", 90);
    expect((await hand()).titles).toEqual([]);
    await making("Maps", 340);
    expect((await hand()).titles).toEqual(["Maps"]);
  });
});

describe("work that never started", () => {
  it("warns after 30 minutes in line, unless that person's cloud is busy with something else", async () => {
    await episode("New", "queued", 29, RAI);
    expect((await hand()).titles).toEqual([]);
    await episode("Old", "queued", 31, RAI);
    expect((await hand()).text).toMatch(/Old .*No signal .*In line since .*the cloud hasn't started on it/);
    expect(await get("/episodes/Old")).toContain("Start the cloud now");
    await signal(RAI, "shows", 1);
    expect((await hand()).titles).toEqual([]);
  });

  it("says when the person's keys are missing", async () => {
    await run("UPDATE invites SET engine_seen = ''");
    await episode("Old", "queued", 31, RAI);
    const h = await hand();
    expect(h.text).toContain("Keys missing");
    expect(h.text).toContain("Rai's keys aren't added yet");
    expect(h.text).not.toContain("No signal");
  });

  it("waits 12 hours when the dashboard cannot start the cloud", async () => {
    await episode("Old", "queued", 60, RAI);
    expect((await hand(noButton)).titles).toEqual([]);
    await run("UPDATE episodes SET updated_at = ?", ago(13 * 60));
    expect((await hand(noButton)).titles).toEqual(["Old"]);
  });

  it("covers an explainer that was asked for, not one that waits for Monday", async () => {
    const id = await topic("Tides", 31);
    await run("INSERT INTO topics (profile, title, source, status, priority, created_at) VALUES ('geography', 'Monday', 'manual', 'approved', 2, ?)", ago(5000));
    expect((await hand()).titles).toEqual(["Tides"]);
    expect(await get(`/topics/${id}`)).toContain("In line since");
    await signal(RAI, "run:9", 1);
    expect((await hand()).titles).toEqual(["Tides"]); // someone else's
    await signal("", "run:9", 1);
    expect((await hand()).titles).toEqual([]); // one at a time per person: the earlier one is still being made
    expect((await hand(noButton)).titles).toEqual([]);
  });
});
