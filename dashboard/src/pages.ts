import { decide, Env, getSettings, now, setSetting } from "./db";
import { dispatch } from "./github";
import { deleteKeys, signedUrl } from "./store";
import { when } from "./posts";
import { CSP, FOOT, libraryTabs, masthead, THEME_CSS } from "./theme";

const PROFILES = ["geography", "history", "science"];

export const esc = (v: unknown): string =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const SHELF: Record<string, string> = { Videos: "/videos", Topics: "/topics", Comments: "/comments", Settings: "/settings" };

function layout(title: string, body: string, msg = "", status = 200): Response {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${THEME_CSS}</style></head><body>
${masthead(SHELF[title] ?? "")}
${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${SHELF[title] ? libraryTabs(SHELF[title]) : ""}${body}${FOOT}</body></html>`;
  return new Response(html, {
    status,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "content-security-policy": CSP,
      "x-content-type-options": "nosniff",
      "cache-control": "no-store",
    },
  });
}

/** A missing page, with the menu, so nobody is stranded on a blank one. */
export const notFound = (back = "/", label = "Back to Today"): Response =>
  layout("Not found", `<p class="center">There is nothing at this address. <a href="${back}">${label}</a></p>`, "", 404);

const VIDEO_WORDS: Record<string, string> = {
  making: "Being made", needs_attention: "Needs attention", awaiting_approval: "Ready for your approval",
  approved: "Approved, ready to upload", rejected: "Rejected", published: "Published",
};
const statusWords = (s: string): string => VIDEO_WORDS[s] ?? s;

const redirect = (path: string, msg = ""): Response =>
  new Response(null, {
    status: 303,
    headers: { location: msg ? `${path}?msg=${encodeURIComponent(msg)}` : path, "cache-control": "no-store" },
  });

const jsonOr = <T>(s: string, fallback: T): T => {
  try {
    const v = JSON.parse(s);
    return v === null || v === undefined ? fallback : v;
  } catch {
    return fallback;
  }
};

const button = (action: string, label: string, fields: Record<string, string> = {}): string =>
  `<form method="post" action="${esc(action)}" style="display:inline">${Object.entries(fields)
    .map(([k, v]) => `<input type="hidden" name="${esc(k)}" value="${esc(v)}">`)
    .join("")}<button>${esc(label)}</button></form>`;

/** Same video-id rules as the Python side: watch?v=ID, youtu.be/ID, shorts/ID; ID is 11 chars of A-Za-z0-9_-. */
export function youtubeId(link: string): string | null {
  const text = link.trim();
  let u: URL;
  try {
    u = new URL(text.includes("://") ? text : `https://${text}`);
  } catch {
    return null;
  }
  if (u.protocol !== "https:" && u.protocol !== "http:") return null;
  const host = u.hostname.toLowerCase().replace(/^(www|m)\./, "");
  let id: string | null = null;
  if (host === "youtube.com") {
    if (u.pathname === "/watch") id = u.searchParams.get("v");
    else id = /^\/shorts\/([^/]+)\/?$/.exec(u.pathname)?.[1] ?? null;
  } else if (host === "youtu.be") {
    id = /^\/([^/]+)\/?$/.exec(u.pathname)?.[1] ?? null;
  }
  return id && /^[A-Za-z0-9_-]{11}$/.test(id) ? id : null;
}

interface VideoRow {
  id: number;
  topic_id: number;
  profile: string;
  slug: string;
  status: string;
  issues: string;
  metadata: string;
  script: string;
  files: string;
  youtube_url: string;
  note: string;
  ai_calls: number;
  minutes: number;
}
interface FileEntry {
  file: string;
  role: string;
  key: string;
}

const videoTitle = (v: VideoRow): string => String(jsonOr<any>(v.metadata, {}).title || v.slug || `Video ${v.id}`);
/** A finished long video, Short or reel that is still in storage, so it can be watched here. */
const watchable = (f: FileEntry): boolean => Boolean(f.key) && /\.(mp4|webm|mov)$/i.test(f.file);
const issueList = (s: string): string =>
  jsonOr<any[]>(s, [])
    .map((i) => `<li class="bad">${esc(i?.check)}: ${esc(i?.detail)}</li>`)
    .join("");

async function form(request: Request): Promise<FormData | null> {
  try {
    return await request.formData();
  } catch {
    return null;
  }
}
const field = (f: FormData, name: string): string => {
  const v = f.get(name);
  return typeof v === "string" ? v : "";
};

export async function handlePages(request: Request, env: Env): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  let m: RegExpExecArray | null;
  if (request.method === "GET") {
    if (path === "/") return home(env, msg);
    if (path === "/videos") return videoList(env, msg);
    if ((m = /^\/videos\/(\d+)$/.exec(path))) return videoPage(env, Number(m[1]), msg);
    if (path === "/topics") return topicsPage(env, msg);
    if (path === "/comments") return commentsPage(env, msg);
    if (path === "/settings") return settingsPage(env, msg);
    return notFound();
  }
  if (request.method !== "POST") return notFound();
  const f = await form(request);
  if (!f) return new Response("Bad form", { status: 400 });
  if ((m = /^\/videos\/(\d+)\/(approve|reject|edit|publish)$/.exec(path))) return videoAction(env, Number(m[1]), m[2], f);
  if (path === "/topics/add") return topicAdd(env, f);
  if ((m = /^\/topics\/(\d+)\/(approve|reject|next|now)$/.exec(path))) return topicAction(env, Number(m[1]), m[2], f);
  if ((m = /^\/comments\/([^/]+)\/(approve|reject|edit)$/.exec(path))) {
    return commentAction(env, decodeURIComponent(m[1]), m[2], f);
  }
  if (path === "/settings") return settingsSave(env, f);
  return notFound();
}

// ---------- Needs attention ----------

async function home(env: Env, msg: string): Promise<Response> {
  return layout("Needs attention", await attentionCards(env), msg);
}

/** The explainer side of "needs you": videos to check, stuck replies, failed jobs. */
export async function attentionCards(env: Env): Promise<string> {
  const db = env.DB;
  const settings = await getSettings(env);
  const [attn, waiting, replies, runs, approved] = await db.batch([
    db.prepare("SELECT * FROM videos WHERE status = 'needs_attention' ORDER BY id DESC"),
    db.prepare("SELECT * FROM videos WHERE status = 'awaiting_approval' ORDER BY id DESC"),
    db.prepare("SELECT * FROM comments WHERE reply_status IN ('drafted','posting','failed') ORDER BY published_at"),
    db.prepare("SELECT * FROM runs WHERE status = 'failed'"),
    db.prepare("SELECT COUNT(*) AS n FROM topics WHERE profile = ? AND status = 'approved'").bind(settings.active_profile),
  ]);
  let body = "";
  const card = (inner: string) => `<div class="card">${inner}</div>`;
  for (const v of attn.results as unknown as VideoRow[]) {
    body += card(`<a href="/videos/${v.id}">${esc(videoTitle(v))}</a> <small>needs attention</small><ul>${issueList(v.issues)}</ul>`);
  }
  for (const v of waiting.results as unknown as VideoRow[]) {
    body += card(`<a href="/videos/${v.id}">${esc(videoTitle(v))}</a> <small>waiting for your approval</small><br>${button(`/videos/${v.id}/approve`, "Approve")}<a href="/videos/${v.id}">Watch first</a>`);
  }
  for (const c of replies.results as any[]) {
    const label =
      c.reply_status === "drafted"
        ? "reply waiting for you"
        : c.reply_status === "posting"
          ? "reply stuck while posting (check YouTube before trying again)"
          : "reply could not be posted";
    body += card(
      `<a href="/comments">${esc(c.author)}</a>: ${esc(c.text)}<br><small>${esc(label)}</small><br>${esc(c.reply || c.draft)}`,
    );
  }
  for (const r of runs.results as any[]) {
    body += card(`Job <b>${esc(r.job)}</b> failed${r.last_end ? ` at ${esc(when(r.last_end))}, Dhaka time` : ""}<br><span class="bad">${esc(r.detail)}</span>`);
  }
  if (settings.topic_mode === "manual" && (approved.results[0] as { n: number }).n === 0) {
    body += card(`No topic chosen for this week. <a href="/topics">Pick one</a>.`);
  }
  return body || "<p>Nothing needs you right now.</p>";
}

// ---------- Videos ----------

async function videoList(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM videos ORDER BY id DESC LIMIT 100").all<VideoRow>()).results;
  const body = rows
    .map((v) => `<div class="card"><a href="/videos/${v.id}">${esc(videoTitle(v))}</a> <small>${esc(statusWords(v.status))}</small></div>`)
    .join("");
  return layout("Videos", body || "<p>No videos yet.</p>", msg);
}

async function videoPage(env: Env, id: number, msg: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const meta = jsonOr<any>(v.metadata, {});
  const script = jsonOr<any>(v.script, {});
  const files = jsonOr<FileEntry[]>(v.files, []);
  const tags = Array.isArray(meta.tags) ? meta.tags.join(", ") : "";
  let body = `<p>Status: <b>${esc(statusWords(v.status))}</b>${v.note ? `<br>Note: ${esc(v.note)}` : ""}</p>`;
  if (meta.progress) body += `<p>${v.status === "making" ? "Now" : "Stopped during"}: ${esc(meta.progress)}</p>`;
  if (v.issues !== "[]") body += `<h2>Issues</h2><ul>${issueList(v.issues)}</ul>`;
  const notes = [...(Array.isArray(meta.qa) ? meta.qa : []).filter((q: any) => q?.check !== "qa:info"), ...(Array.isArray(meta.degraded) ? meta.degraded : [])];
  if (notes.length) body += `<h2>Quality notes</h2><ul>${notes.map((q: any) => `<li>${esc(q?.detail)}</li>`).join("")}</ul>`;

  let players = "";
  for (const f of files) {
    if (!watchable(f)) continue;
    const link = await signedUrl(env, f.key);
    if (link) players += `<p>${esc(f.role)}: ${esc(f.file)}<br><video controls preload="metadata" src="${esc(link)}"></video></p>`;
  }
  body += `<h2>Video</h2>${players || "<p>No stored video files (they are deleted after publishing or rejecting, or storage is not set up).</p>"}`;

  const open = v.status !== "published" && v.status !== "rejected";
  if (open) {
    body += `<h2>Title, description, tags</h2><form method="post" action="/videos/${id}/edit">
<label>Title<input type="text" name="title" value="${esc(meta.title ?? "")}"></label>
<label>Description<textarea name="description">${esc(meta.description ?? "")}</textarea></label>
<label>Tags (separated by commas)<input type="text" name="tags" value="${esc(tags)}"></label>
<button>Save changes</button></form>`;
  }
  if (v.status === "awaiting_approval") body += button(`/videos/${id}/approve`, "Approve");
  if (v.status === "needs_attention" && files.some(watchable)) body += button(`/videos/${id}/approve`, "Approve anyway");
  if (open) {
    body += `<form method="post" action="/videos/${id}/reject"><label>Why reject? (required)<input type="text" name="note"></label><button>Reject and delete files</button></form>`;
  }
  if (v.status === "approved") {
    body += `<h2>Ready to upload</h2><p>Copy these into YouTube Studio, upload the files by hand, then paste the link below.</p>
<label>Title<textarea readonly rows="2">${esc(meta.title ?? "")}</textarea></label>
<label>Description<textarea readonly rows="8">${esc(meta.description ?? "")}</textarea></label>
<label>Tags<textarea readonly rows="3">${esc(tags)}</textarea></label>
<form method="post" action="/videos/${id}/publish"><label>YouTube link<input type="text" name="link" placeholder="https://youtu.be/..."></label><button>Mark as published and delete files</button></form>`;
  }
  if (v.youtube_url) body += `<p>YouTube link: ${esc(v.youtube_url)}</p>`;

  const sections: any[] = Array.isArray(script.sections) ? script.sections : [];
  if (sections.length) {
    body += "<h2>Script</h2>";
    sections.forEach((s, i) => {
      body += `<div class="card"><b>Section ${i + 1}</b><p>${esc(s?.narration)}</p>`;
      const claims: any[] = Array.isArray(s?.claims) ? s.claims : [];
      if (claims.length) {
        body += "<ul>" + claims.map((c) => `<li>${esc(c?.text)}<br><small>${esc(c?.source_url)}<br>&ldquo;${esc(c?.quote)}&rdquo;</small></li>`).join("") + "</ul>";
      }
      body += "</div>";
    });
  }
  body += `<p class="muted">AI calls: ${esc(v.ai_calls)}, minutes: ${esc(v.minutes)}</p>`;
  return layout(videoTitle(v), body, msg);
}

async function deleteVideoFiles(env: Env, v: VideoRow): Promise<number> {
  const files = jsonOr<FileEntry[]>(v.files, []);
  const failed = await deleteKeys(env, files.map((f) => f.key));
  await env.DB.prepare("UPDATE videos SET files = ? WHERE id = ?")
    .bind(JSON.stringify(files.map((f) => (failed.includes(f.key) ? f : { ...f, key: "" }))), v.id)
    .run();
  return failed.length;
}

async function videoAction(env: Env, id: number, action: string, f: FormData): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const back = `/videos/${id}`;
  const stamp = now();
  const ref = String(id);
  if (action === "approve") {
    const anyway = v.status === "needs_attention" && jsonOr<FileEntry[]>(v.files, []).some(watchable);
    if (v.status !== "awaiting_approval" && !anyway) return redirect(back, "This video is not waiting for approval.");
    await env.DB.prepare("UPDATE videos SET status = 'approved', updated_at = ? WHERE id = ?").bind(stamp, id).run();
    if (anyway) await env.DB.prepare("UPDATE topics SET status = 'made' WHERE id = ? AND status = 'failed'").bind(v.topic_id).run();
    await decide(env, "video", ref, "approve", "", "", anyway ? "approved with issues" : "");
    return redirect(back, "Approved. It is ready to upload.");
  }
  if (action === "reject") {
    const note = field(f, "note").trim();
    if (!note) return redirect(back, "Please say why you are rejecting it.");
    if (v.status === "published" || v.status === "rejected") return redirect(back, "This video is already closed.");
    await env.DB.prepare("UPDATE videos SET status = 'rejected', note = ?, updated_at = ? WHERE id = ?").bind(note, stamp, id).run();
    await decide(env, "video", ref, "reject", "", "", note);
    const failed = await deleteVideoFiles(env, v);
    return redirect(back, failed ? `Rejected, but ${failed} stored file(s) could not be deleted.` : "Rejected. Stored files deleted.");
  }
  if (action === "edit") {
    const meta = jsonOr<any>(v.metadata, {});
    const next = {
      title: field(f, "title").trim(),
      description: field(f, "description"),
      tags: field(f, "tags").split(",").map((t) => t.trim()).filter(Boolean),
    };
    const before: Record<string, string> = {
      title: String(meta.title ?? ""),
      description: String(meta.description ?? ""),
      tags: Array.isArray(meta.tags) ? meta.tags.join(", ") : "",
    };
    const after: Record<string, string> = { title: next.title, description: next.description, tags: next.tags.join(", ") };
    const changed = Object.keys(after).filter((k) => after[k] !== before[k]);
    if (!changed.length) return redirect(back, "Nothing changed.");
    await env.DB.prepare("UPDATE videos SET metadata = ?, updated_at = ? WHERE id = ?")
      .bind(JSON.stringify({ ...meta, ...next }), stamp, id)
      .run();
    for (const k of changed) await decide(env, "video", ref, "edit", before[k], after[k], k);
    return redirect(back, "Saved.");
  }
  // publish
  if (v.status !== "approved") return redirect(back, "Approve the video first.");
  const link = field(f, "link").trim();
  if (!youtubeId(link)) {
    return redirect(back, "That is not a YouTube link I understand. Use a watch, youtu.be or shorts link. Nothing was deleted.");
  }
  await env.DB.prepare("UPDATE videos SET status = 'published', youtube_url = ?, updated_at = ? WHERE id = ?").bind(link, stamp, id).run();
  await decide(env, "video", ref, "note", "", link, "published");
  const failed = await deleteVideoFiles(env, v);
  return redirect(back, failed ? `Published, but ${failed} stored file(s) could not be deleted.` : "Published. Stored files deleted.");
}

// ---------- Topics ----------

async function topicsPage(env: Env, msg: string): Promise<Response> {
  const settings = await getSettings(env);
  const rows = (
    await env.DB.prepare(
      "SELECT * FROM topics WHERE profile = ? AND status IN ('proposed','approved') ORDER BY priority DESC, score DESC, id",
    )
      .bind(settings.active_profile)
      .all<any>()
  ).results;
  const failedTopics = (
    await env.DB.prepare("SELECT * FROM topics WHERE profile = ? AND status = 'failed' ORDER BY id DESC")
      .bind(settings.active_profile)
      .all<any>()
  ).results;
  let body = `<p class="muted">Profile: ${esc(settings.active_profile)}</p>`;
  for (const t of failedTopics) {
    body += `<div class="card"><b>${esc(t.title)}</b> <small class="bad">failed</small>
${button(`/topics/${t.id}/approve`, "Try again")}</div>`;
  }
  for (const t of rows) {
    body += `<div class="card"><b>${esc(t.title)}</b> <small>${esc(t.status)}, ${esc(t.source)}, score ${esc(Number(t.score).toFixed(2))}${t.priority ? `, priority ${esc(t.priority)}` : ""}</small>
<p>${esc(t.detail)}</p>${button(`/topics/${t.id}/approve`, "Approve")}${button(`/topics/${t.id}/reject`, "Reject")}${button(`/topics/${t.id}/next`, "Make next")}${button(`/topics/${t.id}/now`, "Make now")}</div>`;
  }
  body += `<h2>Add a topic</h2><form method="post" action="/topics/add">
<label>Title<input type="text" name="title"></label>
<label>Details or source links (optional)<textarea name="detail"></textarea></label>
<button>Add topic</button></form>`;
  return layout("Topics", body, msg);
}

async function topicAdd(env: Env, f: FormData): Promise<Response> {
  const title = field(f, "title").trim();
  if (!title) return redirect("/topics", "A topic needs a title.");
  const { active_profile } = await getSettings(env);
  const res = await env.DB.prepare(
    "INSERT OR IGNORE INTO topics (profile, title, source, detail, status, created_at) VALUES (?, ?, 'manual', ?, 'approved', ?)",
  )
    .bind(active_profile, title, field(f, "detail"), now())
    .run();
  if (!res.meta.changes) return redirect("/topics", "That topic already exists.");
  await decide(env, "topic", String(res.meta.last_row_id), "approve", "", title, "added by hand");
  return redirect("/topics", "Topic added.");
}

async function topicAction(env: Env, id: number, action: string, f: FormData): Promise<Response> {
  const t = await env.DB.prepare("SELECT * FROM topics WHERE id = ?").bind(id).first<any>();
  if (!t) return notFound();
  const ref = String(id);
  if (action === "reject") {
    await env.DB.prepare("UPDATE topics SET status = 'rejected', note = ? WHERE id = ?").bind(field(f, "note"), id).run();
    await decide(env, "topic", ref, "reject", t.title, "", field(f, "note"));
    return redirect("/topics", "Topic rejected.");
  }
  if (action === "approve") {
    await env.DB.prepare("UPDATE topics SET status = 'approved' WHERE id = ?").bind(id).run();
    await decide(env, "topic", ref, "approve", t.title);
    return redirect("/topics", "Topic approved.");
  }
  await env.DB.prepare(
    "UPDATE topics SET status = 'approved', priority = (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics) WHERE id = ?",
  )
    .bind(id)
    .run();
  await decide(env, "topic", ref, "approve", t.title, "", action === "now" ? "make now" : "make next");
  if (action === "next") return redirect("/topics", "This topic will be made next.");
  const settings = await getSettings(env);
  const result = await dispatch(env, settings.github_ref, id);
  return redirect("/topics", result.message);
}

// ---------- Comments ----------

async function commentsPage(env: Env, msg: string): Promise<Response> {
  const rows = (
    await env.DB.prepare("SELECT * FROM comments WHERE reply_status IN ('drafted','posting','failed') ORDER BY published_at").all<any>()
  ).results;
  let body = "";
  for (const c of rows) {
    const q = encodeURIComponent(c.id);
    if (c.reply_status !== "drafted") {
      const stuck = c.reply_status === "posting";
      body += `<div class="card"><b>${esc(c.author)}</b> <small class="bad">${stuck ? "stuck while posting (check YouTube first)" : "could not be posted"}</small><p>${esc(c.text)}</p>
<p>${esc(c.reply || c.draft)}</p>${stuck ? "" : button(`/comments/${q}/approve`, "Approve again")}${button(`/comments/${q}/reject`, "Dismiss")}</div>`;
      continue;
    }
    body += `<div class="card"><b>${esc(c.author)}</b> <small>${esc(c.category)}</small><p>${esc(c.text)}</p>
<form method="post" action="/comments/${q}/edit"><label>Reply<textarea name="reply">${esc(c.reply || c.draft)}</textarea></label><button>Save edit</button></form>
${button(`/comments/${q}/approve`, "Approve")}${button(`/comments/${q}/reject`, "Reject")}</div>`;
  }
  return layout("Comments", body || "<p>No replies waiting.</p>", msg);
}

async function commentAction(env: Env, id: string, action: string, f: FormData): Promise<Response> {
  const c = await env.DB.prepare("SELECT * FROM comments WHERE id = ?").bind(id).first<any>();
  if (!c) return notFound();
  const stamp = now();
  const open = action === "reject" ? ["drafted", "posting", "failed"] : action === "approve" ? ["drafted", "failed"] : ["drafted"];
  if (!open.includes(c.reply_status)) return redirect("/comments", "That reply is no longer waiting.");
  const current = c.reply || c.draft;
  if (action === "edit") {
    const text = field(f, "reply").trim();
    if (!text) return redirect("/comments", "A reply cannot be empty.");
    await env.DB.prepare("UPDATE comments SET reply = ?, updated_at = ? WHERE id = ?").bind(text, stamp, id).run();
    if (text !== current) await decide(env, "reply", id, "edit", current, text);
    return redirect("/comments", "Saved.");
  }
  const status = action === "approve" ? "approved" : "rejected";
  await env.DB.prepare("UPDATE comments SET reply_status = ?, reply = ?, updated_at = ? WHERE id = ?")
    .bind(status, current, stamp, id)
    .run();
  await decide(env, "reply", id, action === "approve" ? "approve" : "reject", current);
  return redirect("/comments", action === "approve" ? "Approved. It will be posted at the next run." : "Rejected.");
}

// ---------- Settings ----------

const sel = (name: string, options: string[], current: string): string =>
  `<select name="${esc(name)}">${options.map((o) => `<option value="${esc(o)}"${o === current ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;

async function settingsPage(env: Env, msg: string): Promise<Response> {
  const s = await getSettings(env);
  const p = s.active_profile;
  const body = `<form method="post" action="/settings">
<label>Active niche profile${sel("active_profile", PROFILES, p)}</label>
<input type="hidden" name="keywords_for" value="${esc(p)}">
<label>Trend keywords for ${esc(p)} (separated by commas; empty means no filter)<textarea name="keywords">${esc(s[`keywords:${p}`])}</textarea></label>
<label>Who picks topics (manual: you; auto: the system)${sel("topic_mode", ["manual", "auto"], s.topic_mode)}</label>
<label>Ask me before a video is ready${sel("video_approval", ["on", "off"], s.video_approval)}</label>
<label>Ask me before replies are posted${sel("reply_approval", ["on", "off"], s.reply_approval)}</label>
<label>Most replies posted per day<input type="number" name="reply_daily_cap" min="0" max="1000" value="${esc(s.reply_daily_cap)}"></label>
<label>What the system has learned from your decisions<textarea name="learned_notes" rows="8">${esc(s.learned_notes)}</textarea></label>
<label>GitHub branch for runs<input type="text" name="github_ref" value="${esc(s.github_ref)}"></label>
<button>Save settings</button></form>`;
  return layout("Settings", body, msg);
}

async function settingsSave(env: Env, f: FormData): Promise<Response> {
  const updates: [string, string][] = [];
  const has = (n: string) => f.has(n);
  const bad = (what: string) => redirect("/settings", `Not saved: ${what}.`);
  if (has("active_profile")) {
    const v = field(f, "active_profile");
    if (!PROFILES.includes(v)) return bad("unknown profile");
    updates.push(["active_profile", v]);
  }
  if (has("keywords")) {
    const forProfile = field(f, "keywords_for");
    if (!PROFILES.includes(forProfile)) return bad("unknown profile for keywords");
    updates.push([`keywords:${forProfile}`, field(f, "keywords").trim()]);
  }
  for (const [name, options] of [["topic_mode", ["manual", "auto"]], ["video_approval", ["on", "off"]], ["reply_approval", ["on", "off"]]] as const) {
    if (!has(name)) continue;
    const v = field(f, name);
    if (!options.includes(v as never)) return bad(`${name} must be one of ${options.join(", ")}`);
    updates.push([name, v]);
  }
  if (has("reply_daily_cap")) {
    const v = field(f, "reply_daily_cap").trim();
    if (!/^\d{1,4}$/.test(v)) return bad("daily reply cap must be a whole number");
    updates.push(["reply_daily_cap", String(Number(v))]);
  }
  if (has("learned_notes")) updates.push(["learned_notes", field(f, "learned_notes")]);
  if (has("github_ref")) {
    const v = field(f, "github_ref").trim();
    if (!/^[\w./-]{1,100}$/.test(v)) return bad("branch name has odd characters");
    updates.push(["github_ref", v]);
  }
  for (const [k, v] of updates) await setSetting(env, k, v);
  return redirect("/settings", "Saved.");
}
