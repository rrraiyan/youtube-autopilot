import { env } from "cloudflare:workers";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { plain } from "../src/words";

const LOCAL = "http://localhost";
const S3 = { S3_ENDPOINT: "https://store.example", S3_BUCKET: "b", S3_REGION: "auto", S3_ACCESS_KEY_ID: "id", S3_SECRET_ACCESS_KEY: "secret" };
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const cloud: any = { ...owner, GITHUB_TOKEN: "t", GITHUB_REPO: "o/r" };
const engine = (path: string, body: unknown) =>
  worker.fetch(new Request(`${LOCAL}${path}`, { method: "POST", headers: { Authorization: "Bearer engine-secret-token", "content-type": "application/json" }, body: JSON.stringify(body) }), env);
const get = async (path: string, e = owner) => (await worker.fetch(new Request(`${LOCAL}${path}`), e)).text();
const post = async (path: string, form: Record<string, string> = {}, e = owner) =>
  new URL((await worker.fetch(new Request(`${LOCAL}${path}`, { method: "POST", headers: { Origin: LOCAL }, body: new URLSearchParams(form) }), e)).headers.get("location")!, LOCAL).searchParams.get("msg");
const status = async (id: string) => (await env.DB.prepare("SELECT status FROM episodes WHERE id = ?").bind(id).first<{ status: string }>())!.status;
const done = { title: "One", series: "bangla-comedy", stage: "done", status: "awaiting_approval" };

beforeEach(async () => {
  for (const t of ["episodes", "posts", "engine_status"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await env.DB.prepare("DELETE FROM shows WHERE kind = 'series'").run();
});
afterEach(() => vi.unstubAllGlobals());

describe("full episodes from the private storage", () => {
  it("plays the file through a signed link that ends after an hour", async () => {
    await engine("/api/episodes/ep1", { ...done, video_key: "episodes/ep1/episode.mp4" });
    const html = await get("/episodes/ep1", { ...owner, ...S3 });
    expect(html).toContain("<video controls playsinline");
    expect(html).toContain("https://store.example/b/episodes/ep1/episode.mp4?");
    expect(html).toContain("X-Amz-Expires=3600");
    expect(html).not.toContain("secret");
  });

  it("says so when the storage is not connected", async () => {
    await engine("/api/episodes/ep1", { ...done, video_key: "episodes/ep1/episode.mp4" });
    expect(await get("/episodes/ep1", { ...owner, S3_ENDPOINT: "" })).toContain("connected to that storage");
  });

  it("refuses a key that is not one of this episode's own videos", async () => {
    for (const key of ["videos/1/long.mp4", "episodes/ep2/x.mp4", "episodes/ep1/../ep2/x.mp4", "episodes/ep1/a/b.mp4", "episodes/ep1/x.txt", "", 5]) {
      expect((await engine("/api/episodes/ep1", { ...done, video_key: key })).status, String(key)).toBe(400);
    }
  });

  it("asks again when an approved episode gets a different video, not when the same one is sent again", async () => {
    await engine("/api/episodes/ep1", { ...done, video_key: "episodes/ep1/a.mp4" });
    await post("/episodes/ep1/approve");
    await engine("/api/episodes/ep1", { ...done, video_key: "episodes/ep1/a.mp4" });
    expect(await status("ep1")).toBe("approved");
    await engine("/api/episodes/ep1", { ...done, video_key: "episodes/ep1/b.mp4" });
    expect(await status("ep1")).toBe("awaiting_approval");
    expect(await env.DB.prepare("SELECT COUNT(*) AS n FROM posts").first("n")).toBe(0);
  });
});

describe("an engine that runs in the cloud only while there is work", () => {
  const queued = (minutes: number, st = "queued") => env.DB.prepare("INSERT INTO episodes (id, status, created_at, updated_at) VALUES ('q', ?, '', ?)")
    .bind(st, new Date(Date.now() - minutes * 60_000).toISOString()).run();

  it("is not called off when nothing is waiting", async () => {
    expect(await get("/", cloud)).toContain("The engine starts when there is work");
  });

  it("is a problem only after work has waited over 30 minutes", async () => {
    await queued(5);
    expect(await get("/", cloud)).toContain("should start soon");
    await env.DB.prepare("DELETE FROM episodes").run();
    await queued(40);
    expect(await get("/", cloud)).toContain("waited over 30 minutes");
  });

  it("does not count an episode waiting for tomorrow's allowance", async () => {
    await queued(300, "waiting");
    const html = await get("/", cloud);
    expect(html).toContain("The engine starts when there is work");
    expect(html).not.toContain("Paused, engine is off");
  });

  it("counts a show being painted, but not one waiting for the free painting allowance", async () => {
    const old = new Date(Date.now() - 5 * 3600_000).toISOString();
    await env.DB.prepare("INSERT INTO shows (slug, name, genre, status, detail, created_at, updated_at) VALUES ('ng', 'Night Guard', 'horror', 'painting', 'Painting every character.', '', ?)").bind(old).run();
    expect(await get("/", cloud)).toContain("waited over 30 minutes");
    await env.DB.prepare("UPDATE shows SET detail = 'Waiting for the free painting allowance. It continues by itself.' WHERE slug = 'ng'").run();
    expect(await get("/", cloud)).toContain("The engine starts when there is work");
  });

  it("starts the job for a request, and keeps the request when GitHub refuses", async () => {
    await engine("/api/episodes/ep1", { ...done, status: "stopped", stage: "voices" });
    const call = vi.fn(async (_: string, __: any) => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", call);
    expect(await post("/episodes/ep1/continue", {}, cloud)).toContain("The cloud engine is starting");
    expect(call.mock.calls[0][0]).toContain("/workflows/shows-engine.yml/dispatches");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(null, { status: 404 })));
    expect(await post("/episodes/ep1/rerun", {}, cloud)).toContain("saved and waits");
    expect(await env.DB.prepare("SELECT rerun + resume AS n FROM episodes WHERE id = 'ep1'").first("n")).toBe(2);
  });

  it("asks a cloud run again but leaves a PC that is watching alone", async () => {
    await engine("/api/episodes/ep1", { ...done, status: "stopped", stage: "voices" });
    const call = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", call);
    await engine("/api/engine", { detail: "watching" });
    await post("/episodes/ep1/continue", {}, cloud);
    expect(call).not.toHaveBeenCalled();
    await engine("/api/engine", { detail: "cloud" });
    await post("/episodes/ep1/rerun", {}, cloud);
    expect(call).toHaveBeenCalledOnce();
  });
});

describe("plain words", () => {
  it("replaces engine log lines and leaves other text alone", () => {
    expect(plain("voices: stopped (attempt 3); waiting 20 min. Gemini's daily allowance resets at 14:00 Dhaka time")).toBe("Waiting for the voice service. It tries again by itself in 20 minutes.");
    expect(plain("render: the episode is ready in out/ep1; its Shorts are ready too")).toBe("The episode is ready.");
    expect(plain("render: the episode is ready in out/ep1; its Shorts could not be finished (see the log)")).toContain("Shorts could not be finished");
    expect(plain("Continues tomorrow at 14:00.")).toBe("Continues tomorrow at 14:00.");
  });
});
