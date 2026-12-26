// Shorts of an episode: the engine sends each one with its texts and a small preview copy; the team watches, edits the
// texts and approves each. The full-quality file stays with the engine, which posts it.
import { did } from "./activity";
import { Env, now } from "./db";
import { requireRunner } from "./runners";
import { by as nameOf, esc, picture } from "./ui";
import { ON_YOUTUBE, schedule, slotNote, unschedule } from "./posts";

const ID = /^[A-Za-z0-9._-]{1,80}$/;
const PREVIEW_MAX = 1_400_000; // bytes; a D1 row holds 2 MB
const COVER_MAX = 400_000;
const STATUS: Record<string, string> = { awaiting_approval: "To approve", approved: "Approved", rejected: "Rejected" };
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const redirect = (path: string, msg: string, hash = "") =>
  new Response(null, { status: 303, headers: { location: `${path}?msg=${encodeURIComponent(msg)}${hash}`, "cache-control": "no-store" } });

export interface ShortRow { episode: string; n: number; title: string; description: string; tags: string; headline: string; why: string; seconds: number; status: string; stamp: string; file: string; cover: string; has_preview: number; updated_at: string }
const COLS = "episode, n, title, description, tags, headline, why, seconds, status, stamp, file, cover, preview IS NOT NULL AS has_preview, updated_at";

const tagText = (v: unknown): string =>
  (Array.isArray(v) ? v.map(String) : String(v ?? "").split(/[\s,]+/)).map((t) => t.replace(/[#<>,\s]/g, "")).filter(Boolean).slice(0, 10).join(" ").slice(0, 300);

/** Engine side: POST /api/episodes/<id>/shorts/<n> one Short; POST /api/episodes/<id>/shorts {count, episode}: all sent. */
export async function handleShortsApi(request: Request, env: Env): Promise<Response | null> {
  const m = /^\/api\/episodes\/([^/]+)\/shorts(?:\/(\d{1,2}))?$/.exec(new URL(request.url).pathname);
  if (!m) return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const id = decodeURIComponent(m[1]);
  if (!ID.test(id)) return json({ error: "bad episode id" }, 400);
  if (me.runner && !(await env.DB.prepare("SELECT 1 FROM episodes WHERE id = ? AND run_by = ?").bind(id, me.runner).first())) return json({ error: "someone else's episode" }, 403);
  if (request.method === "GET" && !m[2]) return json({ shorts: (await env.DB.prepare(`SELECT ${COLS.replace(" cover,", "")} FROM shorts WHERE episode = ? ORDER BY n`).bind(id).all()).results });
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let b: any;
  try { b = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!b || typeof b !== "object") return json({ error: "body must be an object" }, 400);
  const t = now();
  if (!m[2]) {
    if (!Number.isInteger(b.count) || b.count < 0 || b.count > 10) return json({ error: "bad count" }, 400);
    const p = b.episode ?? {};
    await env.DB.batch([
      env.DB.prepare("DELETE FROM shorts WHERE episode = ? AND n > ?").bind(id, b.count),
      env.DB.prepare("DELETE FROM posts WHERE episode = ? AND n > ? AND status IN ('scheduled','failed')").bind(id, b.count),
      env.DB.prepare("UPDATE episodes SET post_title = ?, post_description = ?, post_tags = ? WHERE id = ? AND post_title = ''")  // keeps the team's edits
        .bind(String(p.title ?? "").slice(0, 100), String(p.description ?? "").slice(0, 4000), tagText(p.tags), id),
    ]);
    return json({ ok: true });
  }
  const n = Number(m[2]);
  if (n < 1 || n > 10 || typeof b.title !== "string" || !b.title.trim() || typeof b.stamp !== "string" || !b.stamp) return json({ error: "bad short" }, 400);
  if (b.cover && (!/^data:image\/(jpeg|png);base64,[A-Za-z0-9+/=]+$/.test(b.cover) || b.cover.length > COVER_MAX)) return json({ error: "bad cover" }, 400);
  let preview: Uint8Array | null = null;
  if (b.preview) {
    try { preview = Uint8Array.from(atob(String(b.preview)), (c) => c.charCodeAt(0)); } catch { return json({ error: "bad preview" }, 400); }
    if (preview.length > PREVIEW_MAX) return json({ error: "preview too big" }, 400);
  }
  // the same cut sent again must not undo a decision or an edited title; a new cut starts the review again
  const old = await env.DB.prepare("SELECT stamp FROM shorts WHERE episode = ? AND n = ?").bind(id, n).first<{ stamp: string }>();
  if (old?.stamp === b.stamp) return json({ ok: true, kept: true });
  await unschedule(env, id, n); // the new cut was not the one approved
  await env.DB.prepare(`INSERT OR REPLACE INTO shorts (episode, n, title, description, tags, headline, why, seconds, status, stamp, file, cover, preview, updated_at)
    VALUES (?,?,?,?,?,?,?,?,'awaiting_approval',?,?,?,?,?)`)
    .bind(id, n, b.title.trim().slice(0, 100), String(b.description ?? "").slice(0, 4000), tagText(b.tags), String(b.headline ?? "").slice(0, 200),
      String(b.why ?? "").slice(0, 500), Number(b.seconds) || 0, b.stamp, String(b.file ?? "").slice(0, 300), String(b.cover ?? ""), preview, t).run();
  return json({ ok: true });
}

/** Team side: the preview, and approve / reject / save on one Short or approve-all. */
export async function handleShortPages(request: Request, env: Env, who = ""): Promise<Response | null> {
  const path = new URL(request.url).pathname;
  let m = /^\/episodes\/([^/]+)\/shorts\/(\d{1,2})\/preview\.mp4$/.exec(path);
  if (m && request.method === "GET") return previewFile(request, env, decodeURIComponent(m[1]), Number(m[2]));
  if ((m = /^\/episodes\/([^/]+)\/shorts\/(\d{1,2})\/cover$/.exec(path)) && request.method === "GET") {
    return picture((await env.DB.prepare("SELECT cover FROM shorts WHERE episode = ? AND n = ?").bind(decodeURIComponent(m[1]), Number(m[2])).first<{ cover: string }>())?.cover);
  }
  if (request.method !== "POST") return null;
  const by = nameOf(who);
  const t = now();
  const record = (ref: string, act: string, before: string, after: string) =>
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('short', ?, ?, ?, ?, ?, ?)").bind(ref, act, before, after, `by ${by}`, t);
  if ((m = /^\/episodes\/([^/]+)\/shorts\/approve-all$/.exec(path))) {
    const id = decodeURIComponent(m[1]);
    const mine = (await env.DB.prepare("SELECT n FROM shorts WHERE episode = ? AND status = 'awaiting_approval' ORDER BY n").bind(id).all<{ n: number }>()).results;
    await env.DB.prepare("UPDATE shorts SET status = 'approved', updated_at = ? WHERE episode = ? AND status = 'awaiting_approval'").bind(t, id).run();
    const show = await seriesOf(env, id);
    let first: string | null = null;
    for (const x of mine) { const at = await schedule(env, show, id, x.n); first ??= at; }
    if (mine.length) await env.DB.batch([record(id, "approve", "awaiting_approval", "approved"), did(env, `e:${id}`, who, `Approved ${mine.length} Short${mine.length === 1 ? "" : "s"}.`)]);
    return redirect(`/episodes/${encodeURIComponent(id)}`, `${mine.length} Shorts approved.${mine.length ? ` The first:${slotNote(first)}` : ""}`, "#shorts");
  }
  if (!(m = /^\/episodes\/([^/]+)\/shorts\/(\d{1,2})\/(approve|reject|save)$/.exec(path))) return null;
  const [id, n, action] = [decodeURIComponent(m[1]), Number(m[2]), m[3]];
  const base = `/episodes/${encodeURIComponent(id)}`, hash = `#short-${n}`;
  const s = await env.DB.prepare(`SELECT ${COLS} FROM shorts WHERE episode = ? AND n = ?`).bind(id, n).first<ShortRow>();
  if (!s) return redirect(base, "That Short is not here.");
  if (action === "reject") {
    await env.DB.batch([env.DB.prepare("UPDATE shorts SET status = 'rejected', updated_at = ? WHERE episode = ? AND n = ?").bind(t, id, n), record(`${id}#${n}`, "reject", s.status, "rejected"), did(env, `e:${id}`, who, `Rejected Short ${n}.`)]);
    return redirect(base, `Short ${n} rejected.${(await unschedule(env, id, n)) ? "" : ON_YOUTUBE}`, hash);
  }
  // save and approve both carry the text boxes, so an edit is never lost by tapping Approve
  let f = new FormData();
  try { f = await request.formData(); } catch { /* no boxes sent: keep the texts */ }
  const title = f.has("title") ? String(f.get("title")).trim().slice(0, 100) : s.title;
  if (!title) return redirect(base, "A Short needs a title.", hash);
  const description = f.has("description") ? String(f.get("description")).trim().slice(0, 4000) : s.description;
  const tags = f.has("tags") ? tagText(f.get("tags")) : s.tags;
  const status = action === "approve" ? "approved" : s.status;
  await env.DB.batch([
    env.DB.prepare("UPDATE shorts SET title = ?, description = ?, tags = ?, status = ?, updated_at = ? WHERE episode = ? AND n = ?").bind(title, description, tags, status, t, id, n),
    record(`${id}#${n}`, action === "approve" ? "approve" : "edit", s.status, status),
    did(env, `e:${id}`, who, action === "approve" ? `Approved Short ${n}.` : `Changed the texts of Short ${n}.`),
  ]);
  return redirect(base, action === "approve" ? `Short ${n} approved.${slotNote(await schedule(env, await seriesOf(env, id), id, n))}` : "Saved.", hash);
}

const seriesOf = async (env: Env, id: string) => (await env.DB.prepare("SELECT series FROM episodes WHERE id = ?").bind(id).first<{ series: string }>())?.series ?? "";

async function previewFile(request: Request, env: Env, id: string, n: number): Promise<Response> {
  const r = await env.DB.prepare("SELECT preview FROM shorts WHERE episode = ? AND n = ?").bind(id, n).first<{ preview: ArrayBuffer | number[] | null }>();
  if (!r?.preview) return new Response("Not found", { status: 404 });
  const bytes = new Uint8Array(r.preview as ArrayBuffer);
  const headers: Record<string, string> = { "content-type": "video/mp4", "accept-ranges": "bytes", "cache-control": "private, max-age=300", "x-content-type-options": "nosniff" };
  const range = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get("range") ?? ""); // iPhones only play video served in ranges
  if (range && (range[1] || range[2])) {
    const from = range[1] ? Number(range[1]) : Math.max(0, bytes.length - Number(range[2]));
    const to = range[1] && range[2] ? Math.min(Number(range[2]), bytes.length - 1) : bytes.length - 1;
    if (from > to) return new Response(null, { status: 416, headers: { "content-range": `bytes */${bytes.length}` } });
    return new Response(bytes.slice(from, to + 1), { status: 206, headers: { ...headers, "content-range": `bytes ${from}-${to}/${bytes.length}` } });
  }
  return new Response(bytes, { headers });
}

/** The Shorts section of an episode's page. */
export async function shortsHtml(env: Env, id: string): Promise<string> {
  const rows = (await env.DB.prepare(`SELECT ${COLS} FROM shorts WHERE episode = ? ORDER BY n`).bind(id).all<ShortRow>()).results;
  if (!rows.length) return "";
  const waiting = rows.filter((s) => s.status === "awaiting_approval").length;
  const base = `/episodes/${encodeURIComponent(id)}/shorts`;
  const cards = rows.map((s) => {
    const poster = s.cover ? ` poster="${base}/${s.n}/cover"` : "";
    const media = s.has_preview ? `<video controls playsinline preload="none"${poster} src="${base}/${s.n}/preview.mp4"></video>` : s.cover ? `<img src="${base}/${s.n}/cover" alt="" loading="lazy">` : "";
    const acts = [`<button formaction="${base}/${s.n}/save">Save texts</button>`];
    if (s.status !== "rejected") acts.push(`<button class="no" formaction="${base}/${s.n}/reject" formnovalidate>Reject</button>`);
    if (s.status !== "approved") acts.unshift(`<button class="go" formaction="${base}/${s.n}/approve">Approve</button>`);
    return `<div class="card short" id="short-${s.n}"><div>${media}</div><form method="post" action="${base}/${s.n}/save">
      <p><b>Short ${s.n}</b> · ${Math.round(s.seconds)} s <span class="chip ${esc(s.status)}">${esc(STATUS[s.status] ?? s.status)}</span></p>
      ${s.why ? `<small class="muted">${esc(s.why)}</small>` : ""}
      <label>Title<input type="text" name="title" required maxlength="100" value="${esc(s.title)}"></label>
      <details><summary>Description and hashtags</summary><label>Description<textarea name="description" rows="3" maxlength="4000">${esc(s.description)}</textarea></label>
      <label>Hashtags<input type="text" name="tags" maxlength="300" value="${esc(s.tags)}"></label></details>
      <div class="row">${acts.join("")}</div></form></div>`;
  }).join("");
  const all = waiting > 1 ? `<form method="post" action="${base}/approve-all" class="row" style="margin-bottom:14px"><button class="go">Approve all ${waiting}</button></form>` : "";
  return `<h2 id="shorts">Shorts</h2>${all}${cards}<p class="muted center">These are small previews. YouTube gets the full quality.</p>`;
}
