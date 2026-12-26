import { env } from "cloudflare:workers";
import { afterEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";
import { setSetting } from "../src/db";

const ORIGIN = "http://localhost:8787";
const dev = { ...env, DEV_NO_AUTH: "1" };

async function get(path: string, e = dev) {
  const res = await worker.fetch(new Request(`${ORIGIN}${path}`), e);
  return { status: res.status, text: await res.text() };
}
async function post(path: string, fields: Record<string, string> = {}, e = dev) {
  const res = await worker.fetch(
    new Request(`${ORIGIN}${path}`, { method: "POST", headers: { Origin: ORIGIN }, body: new URLSearchParams(fields), redirect: "manual" }),
    e,
  );
  return { status: res.status, location: res.headers.get("location") ?? "", text: await res.text() };
}
const msgOf = (location: string): string => new URL(location, ORIGIN).searchParams.get("msg") ?? "";

async function addVideo(status: string, extra: { issues?: unknown; meta?: object; files?: unknown } = {}): Promise<number> {
  const t = await env.DB.prepare("INSERT INTO topics (profile, title, source, created_at) VALUES ('geography', ?, 'manual', 'x')")
    .bind(`topic ${Math.random()}`)
    .run();
  const v = await env.DB.prepare(
    `INSERT INTO videos (topic_id, profile, status, metadata, files, issues, script, created_at, updated_at)
     VALUES (?, 'geography', ?, ?, ?, ?, ?, 'x', 'x')`,
  )
    .bind(
      t.meta.last_row_id,
      status,
      JSON.stringify({ title: "Old title", description: "Desc", tags: ["a", "b"], ...extra.meta }),
      JSON.stringify(extra.files ?? [
        { file: "long.mp4", role: "long", key: "videos/1/long.mp4" },
        { file: "short1.mp4", role: "short", key: "videos/1/short1.mp4" },
        { file: "metadata.json", role: "metadata", key: "videos/1/metadata.json" },
        { file: "script.json", role: "script", key: "videos/1/script.json" },
      ]),
      JSON.stringify(extra.issues ?? []),
      JSON.stringify({ sections: [{ narration: "Ships carry cargo.", claims: [{ text: "Claim A", source_url: "https://src.example/a", quote: "quote A" }] }] }),
    )
    .run();
  return v.meta.last_row_id as number;
}
const decisions = async () => (await env.DB.prepare("SELECT * FROM decisions ORDER BY id").all<any>()).results;
const videoRow = (id: number) => env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<any>();

function mockFetch(handler: (req: Request) => Response) {
  const calls: Request[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const req = new Request(input as RequestInfo, init);
    calls.push(req);
    return handler(req);
  });
  return calls;
}
afterEach(() => vi.restoreAllMocks());

describe("needs attention", () => {
  it("needs_attention_lists_failed_runs_and_stuck_replies", async () => {
    await env.DB.prepare("INSERT INTO runs (job, last_start, last_end, status, detail) VALUES ('trends','a','b','failed','feed broke')").run();
    await env.DB.prepare("INSERT INTO runs (job, last_start, status) VALUES ('comments','a','ok')").run();
    for (const [id, status] of [["c1", "posting"], ["c2", "failed"], ["c3", "drafted"], ["c4", "posted"]]) {
      await env.DB.prepare(
        "INSERT INTO comments (id, video_id, author, text, published_at, draft, reply_status, updated_at) VALUES (?, 1, 'au', ?, 'x', 'dr', ?, 'x')",
      ).bind(id, `text-${id}`, status).run();
    }
    await addVideo("needs_attention", { issues: [{ check: "claims", detail: "no source" }] });
    await addVideo("awaiting_approval");
    const { text } = await get("/");
    expect(text).toContain("feed broke");
    expect(text).toContain("text-c1");
    expect(text).toContain("text-c2");
    expect(text).toContain("text-c3");
    expect(text).not.toContain("text-c4");
    expect(text).toContain("claims: no source");
    expect(text).toContain("waiting for your approval");
    expect(text).toContain("No topic chosen");
    await env.DB.prepare("UPDATE topics SET status = 'approved'").run();
    expect((await get("/")).text).not.toContain("No topic chosen");
  });
});

describe("videos", () => {
  it("video_page_shows_players_and_script", async () => {
    const id = await addVideo("awaiting_approval");
    const { text } = await get(`/videos/${id}`);
    expect(text).toMatch(/<video controls[^>]*src="https:\/\/s3\.example\.com\/bucket\/videos\/1\/long\.mp4\?[^"]*X-Amz-Signature=/);
    expect(text).toContain("Claim A");
    expect(text).toContain("https://src.example/a");
  });

  it("approve_writes_decision", async () => {
    const id = await addVideo("awaiting_approval");
    await post(`/videos/${id}/approve`);
    expect((await videoRow(id)).status).toBe("approved");
    expect(await decisions()).toMatchObject([{ kind: "video", ref: String(id), action: "approve" }]);
  });

  it("video_with_issues_can_be_approved_anyway", async () => {
    const id = await addVideo("needs_attention", { issues: [{ check: "media", detail: "18 shots fell back" }] });
    const topicId = (await videoRow(id)).topic_id;
    await env.DB.prepare("UPDATE topics SET status = 'failed' WHERE id = ?").bind(topicId).run();
    const page = await get(`/videos/${id}`);
    expect(page.text).toContain("Approve anyway");
    expect(page.text).toContain("18 shots fell back");
    await post(`/videos/${id}/approve`);
    expect((await videoRow(id)).status).toBe("approved");
    expect(await decisions()).toMatchObject([{ kind: "video", action: "approve", note: "approved with issues" }]);
    const topic = await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(topicId).first<any>();
    expect(topic.status).toBe("made"); // no longer offered as "Try again"
  });

  it("run_without_a_stored_video_cannot_be_approved", async () => {
    const issues = [{ check: "claims", detail: "no source" }];
    for (const files of [[], [{ file: "video.mp4", role: "long", key: "" }], [{ file: "script.json", role: "script", key: "videos/1/script.json" }]]) {
      const id = await addVideo("needs_attention", { issues, files });
      expect((await get(`/videos/${id}`)).text).not.toContain("Approve anyway");
      await post(`/videos/${id}/approve`);
      expect((await videoRow(id)).status).toBe("needs_attention");
    }
    expect(await decisions()).toHaveLength(0);
  });

  it("quality_notes_are_shown_without_the_routine_ones", async () => {
    const id = await addVideo("awaiting_approval", { meta: {
      qa: [{ check: "qa:black", detail: "black for 2.4 s from 0:25 <b>" }, { check: "qa:info", detail: "longest hold is 4.4 s" }],
      degraded: [{ kind: "picture_judge", detail: "165 of 165 pictures unjudged" }],
    } });
    const { text } = await get(`/videos/${id}`);
    expect(text).toContain("black for 2.4 s from 0:25 &lt;b&gt;");
    expect(text).toContain("165 of 165 pictures unjudged");
    expect(text).not.toContain("longest hold");
    expect((await get(`/videos/${await addVideo("awaiting_approval")}`)).text).not.toContain("Quality notes");
  });

  it("video_being_made_shows_its_step", async () => {
    const id = await addVideo("making", { files: [], meta: { progress: "Script: writing <x>" } });
    const { text } = await get(`/videos/${id}`);
    expect(text).toContain("Writing the script.");
    expect(text).toContain('data-poll="10"');
  });

  it("reject_requires_note_and_deletes_files", async () => {
    const id = await addVideo("awaiting_approval");
    const calls = mockFetch(() => new Response(null, { status: 204 }));
    const empty = await post(`/videos/${id}/reject`, { note: "  " });
    expect(msgOf(empty.location)).toContain("say why");
    expect((await videoRow(id)).status).toBe("awaiting_approval");
    expect(calls).toHaveLength(0);
    await post(`/videos/${id}/reject`, { note: "Too long" });
    const row = await videoRow(id);
    expect(row).toMatchObject({ status: "rejected", note: "Too long" });
    expect(calls.map((c) => `${c.method} ${new URL(c.url).pathname}`).sort()).toEqual([
      "DELETE /bucket/videos/1/long.mp4",
      "DELETE /bucket/videos/1/metadata.json",
      "DELETE /bucket/videos/1/script.json",
      "DELETE /bucket/videos/1/short1.mp4",
    ]);
    expect(JSON.parse(row.files).every((f: any) => f.key === "")).toBe(true);
    expect(await decisions()).toMatchObject([{ action: "reject", note: "Too long" }]);
  });

  it("edit_title_records_before_after", async () => {
    const id = await addVideo("awaiting_approval");
    await post(`/videos/${id}/edit`, { title: "New title", description: "Desc", tags: "a, b" });
    expect(JSON.parse((await videoRow(id)).metadata)).toMatchObject({ title: "New title", description: "Desc", tags: ["a", "b"] });
    expect(await decisions()).toMatchObject([{ kind: "video", action: "edit", before: "Old title", after: "New title", note: "title" }]);
  });

  it("bad_youtube_link_rejected_and_nothing_deleted", async () => {
    const id = await addVideo("approved");
    const calls = mockFetch(() => new Response(null, { status: 204 }));
    for (const link of ["", "https://example.com/watch?v=abcdefghijk", "https://youtu.be/short", "https://www.youtube.com/watch?v=abcdefghijkl", "not a link"]) {
      const res = await post(`/videos/${id}/publish`, { link });
      expect(msgOf(res.location)).toContain("not a YouTube link");
    }
    expect(calls).toHaveLength(0);
    const row = await videoRow(id);
    expect(row.status).toBe("approved");
    expect(JSON.parse(row.files)[0].key).toBe("videos/1/long.mp4");
  });

  it("good_link_publishes_and_deletes_files", async () => {
    const id = await addVideo("approved");
    const calls = mockFetch(() => new Response(null, { status: 204 }));
    for (const link of ["https://youtu.be/abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk&t=3", "https://youtube.com/shorts/abc-_fghijk"]) {
      await env.DB.prepare("UPDATE videos SET status = 'approved' WHERE id = ?").bind(id).run();
      const res = await post(`/videos/${id}/publish`, { link });
      expect(msgOf(res.location)).toContain("Published");
    }
    const row = await videoRow(id);
    expect(row).toMatchObject({ status: "published", youtube_url: "https://youtube.com/shorts/abc-_fghijk" });
    expect(calls.filter((c) => c.method === "DELETE").length).toBeGreaterThanOrEqual(2);
  });
});

describe("topics", () => {
  it("make_now_dispatches_with_topic_id_string", async () => {
    const t = await env.DB.prepare("INSERT INTO topics (profile, title, source, created_at) VALUES ('geography','Suez','trend','x')").run();
    const id = t.meta.last_row_id;
    const calls = mockFetch(() => new Response(null, { status: 204 }));
    const res = await post(`/topics/${id}/now`);
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe("https://api.github.com/repos/owner/repo/actions/workflows/engine-make.yml/dispatches");
    expect(calls[0].headers.get("Authorization")).toBe("Bearer gh-test-token");
    expect(calls[0].headers.get("User-Agent")).toBe("youtube-autopilot-dashboard");
    expect(calls[0].headers.get("Accept")).toBe("application/vnd.github+json");
    expect(await calls[0].json()).toEqual({ ref: "main", inputs: { topic_id: String(id), person: "owner" } });
    expect(msgOf(res.location)).toContain("Started");
    expect((await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(id).first<any>()).status).toBe("approved");
    expect(await decisions()).toMatchObject([{ kind: "topic", action: "approve", note: "make now" }]);
  });

  it("make_now_reports_github_error_and_missing_token", async () => {
    const t = await env.DB.prepare("INSERT INTO topics (profile, title, source, created_at) VALUES ('geography','X','trend','x')").run();
    mockFetch(() => new Response("no", { status: 403 }));
    expect(msgOf((await post(`/topics/${t.meta.last_row_id}/now`)).location)).toContain("403");
    vi.restoreAllMocks();
    const calls = mockFetch(() => new Response(null, { status: 204 }));
    const res = await post(`/topics/${t.meta.last_row_id}/now`, {}, { ...dev, GITHUB_TOKEN: "" });
    expect(calls).toHaveLength(0);
    expect(msgOf(res.location)).toContain("next scheduled time");
  });

  it("make_next_sets_priority_above_highest_and_hand_topics_added", async () => {
    await post("/topics/add", { title: "First", detail: "https://src.example" });
    await post("/topics/add", { title: "Second" });
    expect(msgOf((await post("/topics/add", { title: "second" })).location)).toContain("already");
    const rows = (await env.DB.prepare("SELECT id, priority, status, source FROM topics ORDER BY id").all<any>()).results;
    expect(rows.map((r) => [r.status, r.source])).toEqual([["approved", "manual"], ["approved", "manual"]]);
    await post(`/topics/${rows[0].id}/next`);
    await post(`/topics/${rows[1].id}/next`);
    const after = (await env.DB.prepare("SELECT priority FROM topics ORDER BY id").all<any>()).results.map((r) => r.priority);
    expect(after).toEqual([1, 2]);
  });
});

describe("comments", () => {
  it("reply_edit_and_approve_record_decisions", async () => {
    await env.DB.prepare(
      "INSERT INTO comments (id, video_id, author, text, published_at, draft, reply_status, updated_at) VALUES ('c1', 1, 'au', 'hi', 'x', 'Thanks!', 'drafted', 'x')",
    ).run();
    await post("/comments/c1/edit", { reply: "Thank you!" });
    await post("/comments/c1/approve");
    const row = await env.DB.prepare("SELECT * FROM comments WHERE id = 'c1'").first<any>();
    expect(row).toMatchObject({ reply: "Thank you!", reply_status: "approved" });
    expect(await decisions()).toMatchObject([
      { kind: "reply", ref: "c1", action: "edit", before: "Thanks!", after: "Thank you!" },
      { kind: "reply", ref: "c1", action: "approve" },
    ]);
  });
});

describe("retry and dismiss", () => {
  it("failed_topic_listed_and_try_again_approves", async () => {
    const t = await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('geography','Broken','trend','failed','x')").run();
    await env.DB.prepare("INSERT INTO topics (profile, title, source, status, created_at) VALUES ('history','Other','trend','failed','x')").run();
    const page = (await get("/topics")).text;
    expect(page).toContain("Try again");
    expect(page).toContain("Broken");
    expect(page).not.toContain("Other");
    await post(`/topics/${t.meta.last_row_id}/approve`);
    expect((await env.DB.prepare("SELECT status FROM topics WHERE id = ?").bind(t.meta.last_row_id).first<any>()).status).toBe("approved");
    expect(await decisions()).toMatchObject([{ kind: "topic", action: "approve" }]);
  });

  it("stuck_and_failed_replies_can_be_dismissed", async () => {
    for (const [id, status] of [["p1", "posting"], ["f1", "failed"]]) {
      await env.DB.prepare(
        "INSERT INTO comments (id, video_id, author, text, published_at, draft, reply_status, updated_at) VALUES (?, 1, 'au', ?, 'x', 'dr', ?, 'x')",
      ).bind(id, `text-${id}`, status).run();
    }
    const page = (await get("/comments")).text;
    expect(page).toContain("text-p1");
    expect(page).toContain("text-f1");
    expect(page).toContain('action="/comments/f1/approve"');
    expect(page).not.toContain('action="/comments/p1/approve"');
    expect(page).toContain('action="/comments/p1/reject"');
    await post("/comments/p1/approve");
    expect((await env.DB.prepare("SELECT reply_status FROM comments WHERE id = 'p1'").first<any>()).reply_status).toBe("posting");
    await post("/comments/p1/reject");
    await post("/comments/f1/approve");
    const rows = (await env.DB.prepare("SELECT id, reply_status FROM comments ORDER BY id").all<any>()).results;
    expect(rows).toEqual([{ id: "f1", reply_status: "approved" }, { id: "p1", reply_status: "rejected" }]);
    expect(await decisions()).toMatchObject([{ kind: "reply", ref: "p1", action: "reject" }, { kind: "reply", ref: "f1", action: "approve" }]);
  });
});

describe("file cleanup", () => {
  it("failed_delete_keeps_key_and_deleted_keys_are_blanked", async () => {
    const id = await addVideo("awaiting_approval");
    mockFetch((req) => new Response(null, { status: req.url.includes("short1") ? 403 : 204 }));
    const res = await post(`/videos/${id}/reject`, { note: "no" });
    expect(msgOf(res.location)).toContain("1 stored file");
    const files = JSON.parse((await videoRow(id)).files);
    expect(files.map((f: any) => f.key)).toEqual(["", "videos/1/short1.mp4", "", ""]);
  });
});

describe("settings", () => {
  it("settings_switch_saved", async () => {
    const res = await post("/settings", {
      active_profile: "history", keywords_for: "geography", keywords: "ship, port", topic_mode: "auto",
      video_approval: "off", reply_approval: "off", reply_daily_cap: "5", learned_notes: "Short titles", github_ref: "feat/engine",
    });
    expect(msgOf(res.location)).toBe("Saved.");
    const page = (await get("/settings")).text;
    expect(page).toContain('<option value="history" selected>');
    expect(page).toContain('<option value="off" selected>');
    expect(page).toContain("Short titles");
    expect(page).toContain('value="feat/engine"');
    await setSetting(env, "active_profile", "geography");
    expect((await get("/settings")).text).toContain("ship, port");
  });

  it("settings_rejects_bad_values", async () => {
    for (const bad of [{ video_approval: "maybe" }, { active_profile: "cooking" }, { reply_daily_cap: "-1" }, { github_ref: "a b;c" }] as Record<string, string>[]) {
      expect(msgOf((await post("/settings", bad)).location)).toContain("Not saved");
    }
    expect((await env.DB.prepare("SELECT COUNT(*) AS n FROM settings").first<any>()).n).toBe(0);
  });
});

describe("escaping", () => {
  it("pages_escape_html", async () => {
    const evil = `<script>alert("x")</script>`;
    await env.DB.prepare(
      "INSERT INTO comments (id, video_id, author, text, published_at, draft, reply_status, updated_at) VALUES ('c1', 1, ?, ?, 'x', ?, 'drafted', 'x')",
    ).bind(evil, evil, evil).run();
    await env.DB.prepare("INSERT INTO topics (profile, title, source, detail, created_at) VALUES ('geography', ?, 'comment', ?, 'x')").bind(evil, evil).run();
    const id = await addVideo("needs_attention", { issues: [{ check: evil, detail: evil }] });
    await env.DB.prepare("UPDATE videos SET metadata = ? WHERE id = ?").bind(JSON.stringify({ title: evil, description: evil, tags: [evil] }), id).run();
    for (const path of ["/", "/comments", "/topics", "/videos", `/videos/${id}`, `/settings?msg=${encodeURIComponent(evil)}`]) {
      const { text } = await get(path);
      expect(text, path).not.toContain("<script>");
    }
    expect((await get("/comments")).text).toContain("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;");
  });
});
