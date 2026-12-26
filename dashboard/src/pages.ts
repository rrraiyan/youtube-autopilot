import { activityOf, Activity, answer, commentText, did, EXPLAINER_STEPS, isQuestion, noteStatement, panel, reached, talk, Where } from "./activity";
import { decide, Env, getSettings, now, setSetting } from "./db";
import { dispatch } from "./github";
import { deleteKeys, signedUrl } from "./store";
import { when } from "./posts";
import { ASKED, Quiet, quietExplainer, signals } from "./signal";
import { by, count, esc, form as button, live, notFound, page, redirect } from "./ui";

const PROFILES = ["geography", "history", "science"];

export const VIDEO_WORDS: Record<string, string> = {
  making: "Being made", needs_attention: "Needs attention", awaiting_approval: "Ready for your approval",
  approved: "Approved, ready to upload", rejected: "Rejected", published: "Published",
};
const statusWords = (s: string): string => VIDEO_WORDS[s] ?? s;

const jsonOr = <T>(s: string, fallback: T): T => {
  try {
    const v = JSON.parse(s);
    return v === null || v === undefined ? fallback : v;
  } catch {
    return fallback;
  }
};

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
    // the codes of the picture and sound checks mean nothing to a reader; their sentences do
    .map((i) => `<li>${/^(qa:|run$|media$)/.test(String(i?.check)) ? "" : `${esc(i?.check)}: `}${esc(i?.detail)}</li>`)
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

// ---------- Following an explainer ----------

const PROGRESS: [RegExp, number, string][] = [[/^Checking which AI/, 1, "Checking which AI helpers are free."], [/^Research/, 1, "Finding and reading sources."], [/^Script: checking/, 2, "Checking every claim in the script."], [/^Script/, 2, "Writing the script."],
  [/^Pictures/, 3, "Planning a picture for every phrase."], [/^Reels: voic/, 4, "Recording the reels."], [/^Reels: render/, 4, "Putting the reels together."], [/^Reels/, 4, "Choosing pictures for the reels."],
  [/^Long video: voic/, 4, "Recording the long video."], [/^Long video: render/, 4, "Putting the long video together."], [/^Long video/, 4, "Choosing pictures for the long video."]];

/** Where an explainer is on its road, from its topic's state and the maker's last line. */
export function whereTopic(status: string, progress = "", silent: Quiet | null = null): Where {
  const steps = EXPLAINER_STEPS;
  if (silent) return { ...whereTopic(status, progress), mood: "stop", now: silent.text };
  if (status === "making") { const p = PROGRESS.find(([re]) => re.test(progress ?? "")); return { steps, at: p?.[1] ?? 1, mood: "go", now: p?.[2] ?? (progress || "The cloud has started on it.") }; }
  if (status === "made") return { steps, at: 5, mood: "done", now: "Ready." };
  if (status === "failed") return { steps, at: 1, mood: "stop", now: "It didn't work." };
  return { steps, at: 0, mood: "wait", now: "In line. The cloud hasn't started on it yet." };
}

const instant = (env: Env): boolean => Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO);
const topicWait = (env: Env): string => instant(env) ? "The cloud was asked to start. That can take a few minutes. If nothing moves, tap Make now." : "Explainers can't start straight away until the GitHub key is added. Until then the first in line is made on Monday at 12:00, Dhaka time.";
const topicStop = (a: Activity): number => Number(a.stage) || 0;

/** An explainer before its video exists. Once it does, its own page takes over. */
async function topicPage(env: Env, id: number, msg: string): Promise<Response> {
  const [t, v] = await Promise.all([env.DB.prepare(`SELECT t.*, ${ASKED} AS asked FROM topics t WHERE id = ?`).bind(id).first<any>(), env.DB.prepare("SELECT id, status FROM videos WHERE topic_id = ? ORDER BY id DESC LIMIT 1").bind(id).first<{ id: number; status: string }>()]);
  if (!t) return notFound("/topics", "See all topics");
  if (v && !["approved", "proposed"].includes(t.status)) return redirect(`/videos/${v.id}`, msg);
  const rows = await activityOf(env, `t:${id}`), open = ["approved", "proposed"].includes(t.status), silent = quietExplainer(t, await signals(env));
  return page(t.title, "/topics", `<p><span class="chip${silent ? " stopped" : ""}">${silent ? silent.chip : open ? "In line" : esc(String(t.status).replace(/^./, (c) => c.toUpperCase()))}</span> <small>Explainer</small></p>
    ${live("where", t.status === "rejected" ? `<p class="muted">This topic was removed.</p>` : panel(whereTopic(t.status, "", silent), reached(rows, t.created_at, topicStop), open ? `<p>${topicWait(env)}</p>` : ""))}
    ${open ? `<div class="row">${button(`/topics/${id}/now`, "Make now", "main")}${button(`/topics/${id}/reject`, "Remove", "quiet")}</div>` : ""}
    ${talk(rows, `/topics/${id}/comment`, { hint: "Before it is started, your comments are added to the notes the writer reads." })}
    ${t.detail ? `<h2>Your notes</h2><p class="pre">${esc(t.detail)}</p>` : ""}`, { msg, poll: open || t.status === "making" ? 10 : undefined, back: ["/topics", "Explainer topics"] });
}

async function topicComment(request: Request, env: Env, id: number, who: string): Promise<Response> {
  const [t, v] = await Promise.all([env.DB.prepare("SELECT * FROM topics WHERE id = ?").bind(id).first<any>(), env.DB.prepare("SELECT id, status, metadata, updated_at FROM videos WHERE topic_id = ? ORDER BY id DESC LIMIT 1").bind(id).first<any>()]);
  if (!t) return redirect("/topics", "That topic is not here.");
  const open = ["approved", "proposed"].includes(t.status), back = v && !open ? `/videos/${v.id}` : `/topics/${id}`;
  const text = await commentText(request), author = by(who), at = now();
  if (!text) return redirect(back, "Write something first.");
  let kept = "Noted, for everyone who signs in. It doesn't change this video.";
  if (open && !isQuestion(text)) {
    await env.DB.prepare("UPDATE topics SET note = substr(note || ?, 1, 4000) WHERE id = ?").bind(`${t.note ? "\n" : ""}${text}`, id).run();
    kept = "Added to the notes the writer reads.";
  }
  const w = whereTopic(t.status, jsonOr<any>(v?.metadata ?? "", {}).progress, quietExplainer({ ...t, video: v?.id, updated_at: v?.updated_at }, await signals(env)));
  const status = open ? `It's in line and hasn't been started. ${topicWait(env)}` : t.status === "making" ? `It's on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now} I can't say exactly when it will be ready.` : v ? `${statusWords(v.status)}.` : "This topic is closed.";
  await env.DB.batch([noteStatement(env, `t:${id}`, "comment", text, { author, at }), noteStatement(env, `t:${id}`, "reply", answer(status, text, kept), { at: new Date(Date.parse(at) + 1).toISOString() })]);
  return redirect(back, "Comment added.", "#comments");
}

export async function handlePages(request: Request, env: Env, who = ""): Promise<Response> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  let m: RegExpExecArray | null;
  if (request.method === "GET") {
    if (path === "/videos") return videoList(env, msg);
    if ((m = /^\/videos\/(\d+)$/.exec(path))) return videoPage(env, Number(m[1]), msg);
    if (path === "/topics") return topicsPage(env, msg);
    if ((m = /^\/topics\/(\d+)$/.exec(path))) return topicPage(env, Number(m[1]), msg);
    if (path === "/comments") return commentsPage(env, msg);
    if (path === "/settings") return settingsPage(env, msg);
    return notFound();
  }
  if (request.method !== "POST") return notFound();
  if ((m = /^\/topics\/(\d+)\/comment$/.exec(path))) return topicComment(request, env, Number(m[1]), who);
  const f = await form(request);
  if (!f) return new Response("Bad form", { status: 400 });
  if ((m = /^\/videos\/(\d+)\/(approve|reject|edit|publish)$/.exec(path))) return videoAction(env, Number(m[1]), m[2], f, who);
  if (path === "/topics/add") return topicAdd(env, f, who);
  if ((m = /^\/topics\/(\d+)\/(approve|reject|next|now)$/.exec(path))) return topicAction(env, Number(m[1]), m[2], f, who);
  if ((m = /^\/comments\/([^/]+)\/(approve|reject|edit)$/.exec(path))) {
    return commentAction(env, decodeURIComponent(m[1]), m[2], f, who);
  }
  if (path === "/settings") return settingsSave(env, f);
  return notFound();
}

// ---------- For Home ----------

export const JOBS: Record<string, string> = { trends: "Looking for new topics", comments: "Reading and answering YouTube comments", learn: "Learning from your decisions", make: "Making the explainer" };

/** The explainer side of Home: what to review, and what needs a hand. `toReview` counts the videos only. */
export async function attention(env: Env): Promise<{ review: string; problems: string; toReview: number }> {
  const db = env.DB;
  const settings = await getSettings(env);
  const [attn, waiting, replies, runs, approved] = await db.batch([
    db.prepare("SELECT * FROM videos WHERE status = 'needs_attention' ORDER BY id DESC"),
    db.prepare("SELECT * FROM videos WHERE status = 'awaiting_approval' ORDER BY id DESC"),
    db.prepare("SELECT * FROM comments WHERE reply_status IN ('drafted','posting','failed') ORDER BY published_at"),
    db.prepare("SELECT * FROM runs WHERE status = 'failed'"),
    db.prepare("SELECT COUNT(*) AS n FROM topics WHERE profile = ? AND status = 'approved'").bind(settings.active_profile),
  ]);
  const card = (inner: string) => `<div class="card">${inner}</div>`;
  let review = "", problems = "";
  for (const v of waiting.results as unknown as VideoRow[]) {
    review += card(`<h3><a href="/videos/${v.id}">${esc(videoTitle(v))}</a></h3><small>Explainer, waiting for your approval</small><div class="row"><a class="btn main" href="/videos/${v.id}">Watch first</a>${button(`/videos/${v.id}/approve`, "Approve")}</div>`);
  }
  const all = replies.results as any[];
  for (const c of all.slice(0, 5)) {
    const drafted = c.reply_status === "drafted";
    const inner = card(`<small>${drafted ? "Reply waiting for you" : c.reply_status === "posting" ? "Reply stuck while posting. Check YouTube before trying again." : "Reply could not be posted"}</small>
      <p><b>${esc(c.author)}</b>: ${esc(c.text)}</p><p class="muted">${esc(c.reply || c.draft)}</p><a class="btn" href="/comments">Open replies</a>`);
    if (drafted) review += inner; else problems += inner;
  }
  if (all.length > 5) review += card(`<h3><a href="/comments">${count(all.length - 5, "more reply", "more replies")} to look at</a></h3>`);
  for (const v of attn.results as unknown as VideoRow[]) {
    problems += card(`<h3><a href="/videos/${v.id}">${esc(videoTitle(v))}</a></h3><small>Explainer</small> <span class="chip needs_attention">Needs a look</span><ul>${issueList(v.issues)}</ul><a class="btn" href="/videos/${v.id}">Open</a>`);
  }
  for (const r of runs.results as any[]) {
    problems += card(`<h3>${esc(JOBS[r.job] ?? r.job)} didn't work</h3><small>${r.last_end ? `${esc(when(r.last_end))}, Dhaka time. ` : ""}It is tried again at its next run.</small><p>${esc(r.detail)}</p>`);
  }
  if (settings.topic_mode === "manual" && (approved.results[0] as { n: number }).n === 0) {
    problems += card(`<h3>No topic chosen for the next explainer</h3><p class="muted">One is made every Monday from the topics you approve.</p><a class="btn" href="/topics">Pick one</a>`);
  }
  return { review, problems, toReview: waiting.results.length };
}

// ---------- Videos ----------

async function videoList(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM videos ORDER BY id DESC LIMIT 100").all<VideoRow>()).results;
  const body = rows
    .map((v) => `<div class="item"><div class="body"><a class="t" href="/videos/${v.id}">${esc(videoTitle(v))}</a><br><span class="chip ${esc(v.status)}">${esc(statusWords(v.status))}</span></div></div>`)
    .join("");
  return page("Explainers", "/videos", (body ? `<div class="list">${body}</div>` : `<p class="muted">No explainers yet. <a href="/new?kind=explainer">Create one</a>.</p>`), { msg });
}

async function videoPage(env: Env, id: number, msg: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const meta = jsonOr<any>(v.metadata, {});
  const script = jsonOr<any>(v.script, {});
  const files = jsonOr<FileEntry[]>(v.files, []);
  const tags = Array.isArray(meta.tags) ? meta.tags.join(", ") : "";
  let players = "";
  for (const f of files) {
    if (!watchable(f)) continue;
    const link = await signedUrl(env, f.key);
    if (link) players += `<figure style="margin:0 0 16px"><video controls playsinline preload="metadata" src="${esc(link)}"></video>${files.length > 1 ? `<figcaption><small>${esc(String(f.role).replace(/^./, (c) => c.toUpperCase()))}</small></figcaption>` : ""}</figure>`;
  }
  const open = v.status !== "published" && v.status !== "rejected", making = v.status === "making";
  const rows = await activityOf(env, `t:${v.topic_id}`), started = String((v as any).created_at);
  const silent = making ? quietExplainer({ status: "making", video: id, updated_at: (v as any).updated_at }, await signals(env)) : null;
  let body = `${players || (making ? "" : `<p class="msg">${open ? "There is no video to play here yet." : "The video files were deleted when this was closed."}</p>`)}<h1>${esc(videoTitle(v))}</h1>
<p>${silent ? `<span class="chip stopped">${silent.chip}</span>` : `<span class="chip ${esc(v.status)}">${esc(statusWords(v.status))}</span>`} <small>Explainer</small></p>`;
  if (v.note) body += `<p>Note: ${esc(v.note)}</p>`;
  if (making) body += live("where", panel(whereTopic("making", meta.progress, silent), reached(rows, started, topicStop), silent ? "" : `<p class="muted">You can close this page. The finished video appears on Home.</p>`));
  else if (meta.progress) body += `<p>Stopped during: ${esc(meta.progress)}</p>`;
  if (v.youtube_url) body += `<p>${youtubeId(v.youtube_url) ? `<a class="btn" href="https://youtu.be/${esc(youtubeId(v.youtube_url))}" rel="noreferrer">Open on YouTube</a>` : esc(v.youtube_url)}</p>`;
  if (v.issues !== "[]") body += `<h2>What needs a look</h2><ul>${issueList(v.issues)}</ul>`;
  const notes = [...(Array.isArray(meta.qa) ? meta.qa : []).filter((q: any) => q?.check !== "qa:info"), ...(Array.isArray(meta.degraded) ? meta.degraded : [])];
  if (notes.length) body += `<h2>Quality notes</h2><ul>${notes.map((q: any) => `<li>${esc(q?.detail)}</li>`).join("")}</ul>`;
  if (v.status === "awaiting_approval") body += `<div class="decide"><div class="row">${button(`/videos/${id}/approve`, "Approve", "go")}<a class="btn" href="#reject">Reject</a></div></div>`;
  if (v.status === "needs_attention" && files.some(watchable)) body += `<div class="decide"><div class="row">${button(`/videos/${id}/approve`, "Approve anyway", "go")}<a class="btn" href="#reject">Reject</a></div></div>`;
  if (v.status === "approved") {
    body += `<h2>Put it on YouTube</h2><p class="muted">Copy these into YouTube Studio, upload the files by hand, then paste the link below.</p>
<label>Title<textarea readonly rows="2">${esc(meta.title ?? "")}</textarea></label>
<label>Description<textarea readonly rows="8">${esc(meta.description ?? "")}</textarea></label>
<label>Tags<textarea readonly rows="3">${esc(tags)}</textarea></label>
<form method="post" action="/videos/${id}/publish"><label>YouTube link<input type="text" name="link" placeholder="https://youtu.be/..."></label><button class="main">Mark as published and delete the stored files</button></form>`;
  }
  if (making || rows.length) body += talk(rows, `/topics/${v.topic_id}/comment`, { hint: "Notes stay with this explainer for everyone who signs in." });
  if (open && !making) {
    body += `<details${v.status === "approved" ? "" : " open"}><summary>Title, description and tags</summary><form method="post" action="/videos/${id}/edit">
<label>Title<input type="text" name="title" value="${esc(meta.title ?? "")}"></label>
<label>Description<textarea name="description">${esc(meta.description ?? "")}</textarea></label>
<label>Tags <small>separated by commas</small><input type="text" name="tags" value="${esc(tags)}"></label>
<button>Save changes</button></form></details>
<h2 id="reject">Reject it</h2><form method="post" action="/videos/${id}/reject"><label>Why? <small>The writer learns from this.</small><input type="text" name="note" required></label><button class="no">Reject and delete the files</button></form>`;
  }

  const sections: any[] = Array.isArray(script.sections) ? script.sections : [];
  if (sections.length) {
    body += "<details><summary>Script and sources</summary>";
    sections.forEach((s, i) => {
      body += `<div class="card"><b>Part ${i + 1}</b><p>${esc(s?.narration)}</p>`;
      const claims: any[] = Array.isArray(s?.claims) ? s.claims : [];
      if (claims.length) {
        body += "<ul>" + claims.map((c) => `<li>${esc(c?.text)}<br><small>${esc(c?.source_url)}<br>&ldquo;${esc(c?.quote)}&rdquo;</small></li>`).join("") + "</ul>";
      }
      body += "</div>";
    });
    body += "</details>";
  }
  if (!making) body += `<p><small>Took ${esc(Math.round(Number(v.minutes) || 0))} minutes and ${esc(v.ai_calls)} AI requests.</small></p>`;
  return page(videoTitle(v), "/videos", body, { msg, poll: making ? 10 : undefined, heading: false, back: ["/videos", "Explainers"] });
}

async function deleteVideoFiles(env: Env, v: VideoRow): Promise<number> {
  const files = jsonOr<FileEntry[]>(v.files, []);
  const failed = await deleteKeys(env, files.map((f) => f.key));
  await env.DB.prepare("UPDATE videos SET files = ? WHERE id = ?")
    .bind(JSON.stringify(files.map((f) => (failed.includes(f.key) ? f : { ...f, key: "" }))), v.id)
    .run();
  return failed.length;
}

async function videoAction(env: Env, id: number, action: string, f: FormData, who: string): Promise<Response> {
  const v = await env.DB.prepare("SELECT * FROM videos WHERE id = ?").bind(id).first<VideoRow>();
  if (!v) return notFound();
  const back = `/videos/${id}`;
  const stamp = now();
  const ref = String(id), tell = (text: string) => did(env, `t:${v.topic_id}`, who, text).run();
  if (action === "approve") {
    const anyway = v.status === "needs_attention" && jsonOr<FileEntry[]>(v.files, []).some(watchable);
    if (v.status !== "awaiting_approval" && !anyway) return redirect(back, "This video is not waiting for approval.");
    await env.DB.prepare("UPDATE videos SET status = 'approved', updated_at = ? WHERE id = ?").bind(stamp, id).run();
    if (anyway) await env.DB.prepare("UPDATE topics SET status = 'made' WHERE id = ? AND status = 'failed'").bind(v.topic_id).run();
    await decide(env, "video", ref, "approve", "", "", anyway ? "approved with issues" : "");
    await tell(anyway ? "Approved the video, with its known problems." : "Approved the video.");
    return redirect(back, "Approved. It is ready to upload.");
  }
  if (action === "reject") {
    const note = field(f, "note").trim();
    if (!note) return redirect(back, "Please say why you are rejecting it.");
    if (v.status === "published" || v.status === "rejected") return redirect(back, "This video is already closed.");
    await env.DB.prepare("UPDATE videos SET status = 'rejected', note = ?, updated_at = ? WHERE id = ?").bind(note, stamp, id).run();
    await decide(env, "video", ref, "reject", "", "", note);
    await tell(`Rejected the video. ${note}`);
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
    await tell(`Changed the ${changed.join(" and ")}.`);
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
  await tell("Published it on YouTube.");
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
  const cap = (x: unknown) => esc(String(x).replace(/^./, (c) => c.toUpperCase()));
  let body = `<p class="lead">What the ${esc(settings.active_profile)} channel explains next. The top approved topic is made every Monday, or straight away if you ask.</p>
<form method="post" action="/topics/add" class="card"><label style="margin-top:0">Add your own<input type="text" name="title" required placeholder="A topic or a question"></label>
<details><summary>Details or source links</summary><textarea name="detail" aria-label="Details or source links"></textarea></details><button class="main">Add topic</button></form>`;
  for (const t of failedTopics) {
    body += `<div class="card"><h3>${esc(t.title)}</h3><span class="chip failed">Didn't work</span><div class="row">${button(`/topics/${t.id}/approve`, "Try again")}</div></div>`;
  }
  const lined = rows.filter((t) => t.status === "approved"), fresh = rows.filter((t) => t.status !== "approved");
  const card = (t: any) => `<div class="card"><h3><a href="/topics/${t.id}">${esc(t.title)}</a></h3><small>${({ manual: "Added by hand", trend: "Trending", comment: "Asked in a comment" } as Record<string, string>)[t.source] ?? cap(t.source)}</small>${t.detail ? `<p>${esc(t.detail)}</p>` : ""}
<div class="row">${t.status === "approved" ? button(`/topics/${t.id}/now`, "Make now", "main") + button(`/topics/${t.id}/next`, "Make next") : button(`/topics/${t.id}/approve`, "Approve", "main") + button(`/topics/${t.id}/now`, "Make now")}${button(`/topics/${t.id}/reject`, "Remove", "quiet")}</div></div>`;
  body += `<h2>Lined up</h2>${lined.length ? `<div class="grid">${lined.map(card).join("")}</div>` : `<p class="muted">None yet. Approve a suggestion or add your own.</p>`}
<h2>Suggestions</h2>${fresh.length ? `<div class="grid">${fresh.map(card).join("")}</div>` : `<p class="muted">New suggestions arrive with the daily run.</p>`}`;
  return page("Explainer topics", "/topics", body, { msg });
}

async function topicAdd(env: Env, f: FormData, who: string): Promise<Response> {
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
  await did(env, `t:${res.meta.last_row_id}`, who, "Added the topic.").run();
  return redirect("/topics", "Topic added.");
}

async function topicAction(env: Env, id: number, action: string, f: FormData, who: string): Promise<Response> {
  const t = await env.DB.prepare("SELECT * FROM topics WHERE id = ?").bind(id).first<any>();
  if (!t) return notFound();
  const ref = String(id);
  if (action === "reject") {
    await env.DB.prepare("UPDATE topics SET status = 'rejected', note = ? WHERE id = ?").bind(field(f, "note"), id).run();
    await decide(env, "topic", ref, "reject", t.title, "", field(f, "note"));
    await did(env, `t:${id}`, who, `Rejected the topic. ${field(f, "note")}`.trim()).run();
    return redirect("/topics", "Topic rejected.");
  }
  if (action === "approve") {
    await env.DB.prepare("UPDATE topics SET status = 'approved' WHERE id = ?").bind(id).run();
    await decide(env, "topic", ref, "approve", t.title);
    await did(env, `t:${id}`, who, "Approved the topic.").run();
    return redirect("/topics", "Topic approved.");
  }
  await env.DB.prepare(
    "UPDATE topics SET status = 'approved', priority = (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics) WHERE id = ?",
  )
    .bind(id)
    .run();
  await decide(env, "topic", ref, "approve", t.title, "", action === "now" ? "make now" : "make next");
  await did(env, `t:${id}`, who, action === "now" ? "Asked to make this one now." : "Moved to the front of the line.").run();
  if (action === "next") return redirect("/topics", "This topic will be made next.");
  const settings = await getSettings(env);
  const result = await dispatch(env, settings.github_ref, id, who);
  return redirect(`/topics/${id}`, result.message);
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
      body += `<div class="card"><b>${esc(c.author)}</b> <span class="chip failed">${stuck ? "Stuck while posting, check YouTube first" : "Could not be posted"}</span><p>${esc(c.text)}</p>
<p class="muted">${esc(c.reply || c.draft)}</p><div class="row">${stuck ? "" : button(`/comments/${q}/approve`, "Approve again")}${button(`/comments/${q}/reject`, "Dismiss", "quiet")}</div></div>`;
      continue;
    }
    body += `<div class="card"><b>${esc(c.author)}</b><p>${esc(c.text)}</p>
<form method="post" action="/comments/${q}/edit"><label>Reply<textarea name="reply" rows="3">${esc(c.reply || c.draft)}</textarea></label><button>Save edit</button></form>
<div class="row">${button(`/comments/${q}/approve`, "Approve", "go")}${button(`/comments/${q}/reject`, "Reject", "no")}</div></div>`;
  }
  return page("YouTube replies", "/comments", `<p class="lead">Answers drafted for comments on your explainers. Approved ones are posted at the next daily run. If you change the words, save before you approve.</p>${body ? `<div class="grid">${body}</div>` : `<p class="muted">No replies waiting.</p>`}`, { msg });
}

async function commentAction(env: Env, id: string, action: string, f: FormData, who: string): Promise<Response> {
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
    if (text !== current) {
      await decide(env, "reply", id, "edit", current, text);
      await did(env, `r:${id}`, who, "Changed the reply.").run();
    }
    return redirect("/comments", "Saved.");
  }
  const status = action === "approve" ? "approved" : "rejected";
  await env.DB.prepare("UPDATE comments SET reply_status = ?, reply = ?, updated_at = ? WHERE id = ?")
    .bind(status, current, stamp, id)
    .run();
  await decide(env, "reply", id, action === "approve" ? "approve" : "reject", current);
  await did(env, `r:${id}`, who, action === "approve" ? "Approved the reply." : "Rejected the reply.").run();
  return redirect("/comments", action === "approve" ? "Approved. It will be posted at the next run." : "Rejected.");
}

// ---------- Settings ----------

const sel = (name: string, options: [string, string][], current: string): string =>
  `<select name="${esc(name)}">${options.map(([o, l]) => `<option value="${esc(o)}"${o === current ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;

/** What the dashboard is connected to. Only whether each value is there is shown, never the value. */
async function connections(env: Env): Promise<string> {
  const [shows, st] = await env.DB.batch([
    env.DB.prepare("SELECT slug, name, yt_channel, yt_problem FROM shows WHERE kind = 'series' AND status = 'ready' ORDER BY name"),
    env.DB.prepare("SELECT seen_at FROM engine_status WHERE id = 1"),
  ]);
  const seen = (st.results[0] as { seen_at: string } | undefined)?.seen_at;
  const line = (ok: boolean, name: string, text: string) => `<div class="item"><div class="body"><b>${esc(name)}</b><br><small>${esc(text)}</small></div><span class="chip ${ok ? "approved" : ""}">${ok ? "Connected" : "Not yet"}</span></div>`;
  const start = Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO), store = Boolean(env.S3_ENDPOINT && env.S3_BUCKET && env.S3_REGION && env.S3_ACCESS_KEY_ID && env.S3_SECRET_ACCESS_KEY);
  return `<h2>Connections</h2><div class="list">
    ${line(start, "Instant start", start ? "Create starts the cloud straight away." : "Your requests wait for the cloud's own check, every few hours. It needs a GitHub key from the repository's owner.")}
    ${line(store, "Video storage", store ? "Finished videos play here." : "Finished videos can't play here until the storage details are added.")}
    ${(shows.results as any[]).map((s) => line(Boolean(s.yt_channel) && !s.yt_problem, `YouTube: ${s.name}`, s.yt_problem || s.yt_channel || "Approved videos wait on the schedule until a channel is connected.")).join("")}</div>
    <p><small>${seen ? `The cloud last reported ${esc(when(seen))}, Dhaka time.` : "The cloud has not reported yet."}</small></p>`;
}

async function settingsPage(env: Env, msg: string): Promise<Response> {
  const s = await getSettings(env);
  const p = s.active_profile;
  const ask: [string, string][] = [["on", "Yes, ask me"], ["off", "No, go ahead"]];
  const body = `${await connections(env)}
<p>Posting times, look and channel name are set on each <a href="/projects">show's page</a>.</p>
<h2>Explainers</h2><form method="post" action="/settings">
<label>Subject${sel("active_profile", PROFILES.map((x) => [x, x.replace(/^./, (c) => c.toUpperCase())]), p)}</label>
<input type="hidden" name="keywords_for" value="${esc(p)}">
<label>Words to look for in trends <small>separated by commas; empty means everything</small><textarea name="keywords" rows="2">${esc(s[`keywords:${p}`])}</textarea></label>
<label>Who picks the topics?${sel("topic_mode", [["manual", "I do"], ["auto", "Pick for me"]], s.topic_mode)}</label>
<label>Ask me before a video is ready to upload?${sel("video_approval", ask, s.video_approval)}</label>
<label>Ask me before a reply is posted?${sel("reply_approval", ask, s.reply_approval)}</label>
<label>Most replies posted in a day<input type="number" name="reply_daily_cap" min="0" max="1000" value="${esc(s.reply_daily_cap)}"></label>
<details><summary>Advanced</summary>
<label>What the writer has learned from your decisions<textarea name="learned_notes" rows="8">${esc(s.learned_notes)}</textarea></label>
<label>Code version the explainer jobs run <small>a GitHub branch; leave it unless asked</small><input type="text" name="github_ref" value="${esc(s.github_ref)}"></label></details>
<button class="big">Save settings</button></form>`;
  return page("Settings", "/settings", body, { msg });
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
