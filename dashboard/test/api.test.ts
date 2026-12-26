import { env } from "cloudflare:workers";
import { describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { setSetting } from "../src/db";
import { deleteKeys, signedUrl } from "../src/store";

const ORIGIN = "https://dash.example.com";

async function api(method: string, path: string, body?: unknown, e = env): Promise<{ status: number; data: any }> {
  const res = await worker.fetch(
    new Request(`${ORIGIN}${path}`, {
      method,
      headers: { Authorization: `Bearer ${env.ENGINE_TOKEN}`, "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
    e,
  );
  return { status: res.status, data: await res.json() };
}
const post = (path: string, body: unknown) => api("POST", path, body);
const state = async () => (await api("GET", "/api/state")).data;
const topic = (title: string, extra = {}) => ({ profile: "geography", title, source: "manual", detail: "", score: 0.5, ...extra });

async function newTopicAndVideo(title = "T") {
  await post("/api/topics", { topics: [topic(title)] });
  const id = (await env.DB.prepare("SELECT id FROM topics WHERE title = ?").bind(title).first<{ id: number }>())!.id;
  const v = await post("/api/videos", { topic_id: id, profile: "geography" });
  return { topicId: id, videoId: v.data.id as number };
}

describe("settings", () => {
  it("settings_api_rejects_other_keys", async () => {
    for (const key of ["video_approval", "reply_approval", "topic_mode", "github_ref"]) {
      expect((await post("/api/settings", { key, value: "off" })).status).toBe(400);
    }
    expect((await state()).settings.video_approval).toBe("on");
    expect((await post("/api/settings", { key: "learned_notes", value: "Short titles." })).status).toBe(200);
    expect((await state()).settings.learned_notes).toBe("Short titles.");
  });
});

describe("topics", () => {
  it("topics_deduplicated_case_insensitive", async () => {
    const first = await post("/api/topics", { topics: [topic("Suez Canal"), topic("suez canal"), topic("Panama Canal")] });
    expect(first.data.added).toBe(2);
    const again = await post("/api/topics", { topics: [topic("SUEZ CANAL")] });
    expect(again.data.added).toBe(0);
    const other = await post("/api/topics", { topics: [topic("Suez Canal", { profile: "history" })] });
    expect(other.data.added).toBe(1);
  });

  it("topic_status_can_be_set", async () => {
    await post("/api/topics", { topics: [topic("A")] });
    const t = (await state()).topics[0];
    expect((await post(`/api/topics/${t.id}`, { status: "approved", note: "go" })).status).toBe(200);
    expect((await state()).topics[0]).toMatchObject({ status: "approved", note: "go" });
    expect((await post(`/api/topics/${t.id}`, { status: "bogus" })).status).toBe(400);
  });
});

describe("topics note", () => {
  it("topic_status_without_note_keeps_note", async () => {
    await post("/api/topics", { topics: [topic("A")] });
    const t = (await state()).topics[0];
    await post(`/api/topics/${t.id}`, { status: "approved", note: "keep me" });
    await post(`/api/topics/${t.id}`, { status: "made" });
    const row = await env.DB.prepare("SELECT status, note FROM topics WHERE id = ?").bind(t.id).first<any>();
    expect(row).toEqual({ status: "made", note: "keep me" });
  });
});

describe("videos", () => {
  it("video_auto_approved_when_approval_off_and_no_issues", async () => {
    await setSetting(env, "video_approval", "off");
    const { videoId } = await newTopicAndVideo();
    await post(`/api/videos/${videoId}`, { status: "awaiting_approval", issues: [] });
    const row = await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(videoId).first<{ status: string }>();
    expect(row!.status).toBe("approved");
  });

  it("video_with_approval_on_waits_for_owner", async () => {
    const { videoId } = await newTopicAndVideo();
    await post(`/api/videos/${videoId}`, { status: "awaiting_approval", issues: [] });
    const row = await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(videoId).first<{ status: string }>();
    expect(row!.status).toBe("awaiting_approval");
  });

  it("video_with_issues_never_auto_approved", async () => {
    await setSetting(env, "video_approval", "off");
    const { videoId } = await newTopicAndVideo();
    await post(`/api/videos/${videoId}`, { status: "awaiting_approval", issues: [{ check: "claims", detail: "x" }] });
    const row = await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(videoId).first<{ status: string }>();
    expect(row!.status).toBe("awaiting_approval");
  });

  it("stuck_making_marked_on_new_video", async () => {
    const { topicId, videoId } = await newTopicAndVideo("Old");
    const old = new Date(Date.now() - 6 * 3600_000).toISOString();
    await env.DB.prepare("UPDATE videos SET updated_at = ? WHERE id = ?").bind(old, videoId).run();
    await post("/api/topics", { topics: [topic("New")] });
    const newId = (await env.DB.prepare("SELECT id FROM topics WHERE title = 'New'").first<{ id: number }>())!.id;
    const created = await post("/api/videos", { topic_id: newId, profile: "geography" });
    expect(created.data.id).toBeGreaterThan(videoId);
    const stuck = await env.DB.prepare("SELECT status, issues FROM videos WHERE id = ?").bind(videoId).first<any>();
    expect(stuck.status).toBe("needs_attention");
    expect(JSON.parse(stuck.issues)).toContainEqual({
      check: "run",
      detail: "Run stopped before it finished (timed out or cancelled).",
    });
    const t = await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(topicId).first<any>();
    expect(t.status).toBe("failed");
    const t2 = await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(newId).first<any>();
    expect(t2.status).toBe("making");
    const fresh = await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(created.data.id).first<any>();
    expect(fresh.status).toBe("making");
  });

  it("state_sweeps_stuck_videos_and_runs", async () => {
    const { topicId, videoId } = await newTopicAndVideo("Old");
    const old = new Date(Date.now() - 6 * 3600_000).toISOString();
    await env.DB.prepare("UPDATE videos SET updated_at = ? WHERE id = ?").bind(old, videoId).run();
    await env.DB.prepare("INSERT INTO runs (job, last_start, status) VALUES ('make', ?, 'started')").bind(old).run();
    await env.DB.prepare("INSERT INTO runs (job, last_start, status) VALUES ('trends', ?, 'started')").bind(new Date().toISOString()).run();
    await state();
    const v = await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(videoId).first<any>();
    expect(v.status).toBe("needs_attention");
    expect((await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(topicId).first<any>()).status).toBe("failed");
    const make = await env.DB.prepare("SELECT status, detail FROM runs WHERE job = 'make'").first<any>();
    expect(make).toEqual({ status: "failed", detail: "Run stopped before it finished (timed out or cancelled)." });
    expect((await env.DB.prepare("SELECT status FROM runs WHERE job = 'trends'").first<any>()).status).toBe("started");
  });

  it("run_inside_githubs_5_hours_is_not_stuck", async () => {
    const { videoId } = await newTopicAndVideo("Slow");
    const started = new Date(Date.now() - 5 * 3600_000).toISOString();
    await env.DB.prepare("UPDATE videos SET updated_at = ? WHERE id = ?").bind(started, videoId).run();
    await env.DB.prepare("INSERT INTO runs (job, last_start, status) VALUES ('make', ?, 'started')").bind(started).run();
    await state();
    expect((await env.DB.prepare("SELECT status FROM videos WHERE id = ?").bind(videoId).first<any>()).status).toBe("making");
    expect((await env.DB.prepare("SELECT status FROM runs WHERE job = 'make'").first<any>()).status).toBe("started");
  });

  it("video_fields_are_stored", async () => {
    const { videoId } = await newTopicAndVideo();
    await post(`/api/videos/${videoId}`, {
      slug: "s", metadata: { title: "Hi" }, files: [{ file: "a.mp4", role: "long", key: "videos/1/a.mp4" }], ai_calls: 4, minutes: 2.5,
    });
    const row = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(videoId).first<any>();
    expect(row).toMatchObject({ slug: "s", ai_calls: 4, minutes: 2.5 });
    expect(JSON.parse(row.metadata)).toEqual({ title: "Hi" });
    expect(JSON.parse(row.files)[0].key).toBe("videos/1/a.mp4");
  });
});

const comment = (id: string, extra = {}) => ({
  id, video_id: 1, author: "a", text: "t", likes: 1, published_at: "2026-11-17T00:00:00Z", category: "thanks", draft: "Thanks!", ...extra,
});

describe("comments", () => {
  it("comments_insert_leaves_existing_unchanged", async () => {
    expect((await post("/api/comments", { comments: [comment("c1"), comment("c2", { draft: "" })] })).data.added).toBe(2);
    await post("/api/comments/c1", { reply_status: "approved", reply: "Edited" });
    const again = await post("/api/comments", { comments: [comment("c1", { draft: "Other", text: "changed" })] });
    expect(again.data.added).toBe(0);
    const row = await env.DB.prepare("SELECT * FROM comments WHERE id = 'c1'").first<any>();
    expect(row).toMatchObject({ text: "t", draft: "Thanks!", reply: "Edited", reply_status: "approved" });
    const c2 = await env.DB.prepare("SELECT reply_status FROM comments WHERE id = 'c2'").first<any>();
    expect(c2.reply_status).toBe("none");
  });

  it("empty_reply_does_not_clear_stored_reply", async () => {
    await post("/api/comments", { comments: [comment("c1")] });
    await post("/api/comments/c1", { reply_status: "approved", reply: "Edited" });
    await post("/api/comments/c1", { reply_status: "posting" });
    await post("/api/comments/c1", { reply_status: "posted", reply: "" });
    const row = await env.DB.prepare("SELECT reply, reply_status FROM comments WHERE id = 'c1'").first<any>();
    expect(row).toEqual({ reply: "Edited", reply_status: "posted" });
  });

  it("posted_sets_posted_at_and_counts_today", async () => {
    await post("/api/comments", { comments: [comment("c1")] });
    await post("/api/comments/c1", { reply_status: "approved" });
    await post("/api/comments/c1", { reply_status: "posting" });
    await post("/api/comments/c1", { reply_status: "posted" });
    expect((await state()).replies_posted_today).toBe(1);
  });

  it("engine_cannot_override_owner_decisions", async () => {
    await post("/api/comments", { comments: [comment("c1")] });
    await env.DB.prepare("UPDATE comments SET reply_status = 'rejected' WHERE id = 'c1'").run();
    for (const status of ["approved", "posting", "posted", "drafted"]) {
      const res = await post("/api/comments/c1", { reply_status: status, reply: "x" });
      expect(res).toEqual({ status: 409, data: { error: "conflict" } });
    }
    const row = await env.DB.prepare("SELECT reply, reply_status FROM comments WHERE id = 'c1'").first<any>();
    expect(row).toEqual({ reply: "", reply_status: "rejected" });
    await post("/api/comments", { comments: [comment("c2")] });
    expect((await post("/api/comments/c2", { reply_status: "posted" })).status).toBe(409);
    expect((await post("/api/comments/c2", { reply_status: "approved" })).status).toBe(200);
    expect((await post("/api/comments/c2", { reply_status: "approved" })).status).toBe(200);
    expect((await post("/api/comments/c2", { reply_status: "posting" })).status).toBe(200);
    expect((await post("/api/comments/c2", { reply_status: "failed" })).status).toBe(200);
    expect((await post("/api/comments/nope", { reply_status: "approved" })).status).toBe(404);
  });
});

describe("state", () => {
  it("state_lists_active_profile_topics_and_reply_fields", async () => {
    await post("/api/topics", { topics: [topic("Geo one"), topic("Hist one", { profile: "history" })] });
    await post("/api/comments", {
      comments: [comment("c1"), comment("c2", { draft: "" }), comment("c3", { category: "answered", draft: "See the video" })],
    });
    await post("/api/comments/c3", { reply_status: "approved", reply: "Edited reply" });
    const s = await state();
    expect(s.settings.active_profile).toBe("geography");
    expect(s.settings.reply_daily_cap).toBe("20");
    expect(s.settings["keywords:geography"]).toBe("");
    expect(s.topics.map((t: any) => t.title)).toEqual(["Geo one"]);
    expect(s.known_comment_ids.sort()).toEqual(["c1", "c2", "c3"]);
    expect(s.replies).toEqual([
      { id: "c1", video_id: 1, category: "thanks", text: "t", reply_status: "drafted", reply: "Thanks!" },
      { id: "c3", video_id: 1, category: "answered", text: "t", reply_status: "approved", reply: "Edited reply" },
    ]);
    expect(s.replies_posted_today).toBe(0);
    expect(s.decisions).toEqual([]);
  });

  it("state_gives_the_explainer_engine_only_explainer_decisions", async () => {
    const add = (kind: string, ref: string) =>
      env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES (?, ?, 'edit', '', '', '', '2026-12-23')").bind(kind, ref).run();
    for (const kind of ["video", "topic", "reply"]) await add(kind, "mine");
    for (let i = 0; i < 60; i++) await add(["episode", "short", "post"][i % 3], "shows");
    expect((await state()).decisions.map((d: any) => d.kind)).toEqual(["reply", "topic", "video"]);
  });

  it("state_lists_videos_with_recent_youtube_url", async () => {
    const { videoId } = await newTopicAndVideo();
    expect((await state()).videos).toEqual([]);
    await env.DB.prepare("UPDATE videos SET youtube_url = 'https://youtu.be/abcdefghijk' WHERE id = ?").bind(videoId).run();
    expect((await state()).videos).toEqual([{ id: videoId, youtube_url: "https://youtu.be/abcdefghijk" }]);
    const old = new Date(Date.now() - 31 * 86400_000).toISOString();
    await env.DB.prepare("UPDATE videos SET status = 'published', updated_at = ? WHERE id = ?").bind(old, videoId).run();
    expect((await state()).videos).toEqual([]);
  });
});

describe("runs", () => {
  it("run_started_then_ok", async () => {
    await post("/api/runs/trends", { status: "started" });
    let row = await env.DB.prepare("SELECT * FROM runs WHERE job = 'trends'").first<any>();
    expect(row).toMatchObject({ status: "started", last_end: "" });
    await post("/api/runs/trends", { status: "ok", detail: "3 topics" });
    row = await env.DB.prepare("SELECT * FROM runs WHERE job = 'trends'").first<any>();
    expect(row).toMatchObject({ status: "ok", detail: "3 topics" });
    expect(row.last_end).not.toBe("");
  });
});

describe("store", () => {
  it("signed_url_has_signature_and_expiry", async () => {
    const url = new URL(await signedUrl(env, "videos/1/my video.mp4", 600));
    expect(url.origin).toBe("https://s3.example.com");
    expect(url.pathname).toBe("/bucket/videos/1/my%20video.mp4");
    expect(url.searchParams.get("X-Amz-Expires")).toBe("600");
    expect(url.searchParams.get("X-Amz-Signature")).toMatch(/^[0-9a-f]{64}$/);
    expect(url.searchParams.get("X-Amz-Credential")).toContain("AKIATEST/");
  });

  it("missing_s3_settings_gives_empty_link_and_no_delete", async () => {
    const bare = { ...env, S3_ENDPOINT: "" };
    expect(await signedUrl(bare, "k")).toBe("");
    expect(await deleteKeys(bare, ["k"])).toEqual([]);
  });

  it("delete_keys_returns_failed_keys", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) =>
      new Response(null, { status: String((input as Request).url ?? input).includes("bad") ? 403 : 204 }),
    );
    expect(await deleteKeys(env, ["videos/1/ok.mp4", "", "videos/1/bad.mp4"])).toEqual(["videos/1/bad.mp4"]);
    vi.restoreAllMocks();
  });
});
