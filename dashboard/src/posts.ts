// Posting to YouTube: approving puts a video in its project's next free slot, /calendar shows the plan, and the PC
// uploads each one ahead of time as private with a go-live time, so YouTube publishes it even if the PC is off by then.
// The Google sign-in lives only on the PC; nothing secret is stored here.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { esc } from "./pages";
import { parseSlots, Slot } from "./shows";
import { CSP, FOOT, masthead, THEME_CSS } from "./theme";

const DHAKA = 6 * 3600_000; // no summer time in Bangladesh
const DAY = 86_400_000;
const LEAD = 30 * 60_000; // the PC needs time to upload before a slot
const AHEAD = DAY; // uploaded at most this long before going live, so there is time to change your mind
const STALE = 2 * 3600_000;
const SLUG = /^[a-z0-9][a-z0-9-]{0,60}$/;
const WEEK = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const redirect = (path: string, msg: string) => new Response(null, { status: 303, headers: { location: `${path}?msg=${encodeURIComponent(msg)}`, "cache-control": "no-store" } });

export interface PostRow { id: number; show: string; episode: string; n: number; type: string; slot_at: string; status: string; youtube_id: string; error: string; views: number | null; likes: number | null; comments: number | null; minutes: number | null; avg_pct: number | null; subs: number | null; title?: string; updated_at: string }

/** Is this slot on that weekday (0 = Sunday, Dhaka)? */
export const runsOn = (s: Slot, day: number) =>
  s.days === "daily" || s.days === WEEK[day] || (s.days === "weekdays" && day <= 4) || (s.days === "weekend" && day >= 5);

/** Every slot time from `from` for `days` days, soonest first. */
export function slotTimes(slots: Slot[], from: number, days: number): { at: string; type: string }[] {
  const midnight = Math.floor((from + DHAKA) / DAY) * DAY; // Dhaka midnight, on a UTC clock
  const out: { at: string; type: string }[] = [];
  for (let d = 0; d < days; d++) {
    const day = midnight + d * DAY;
    for (const s of slots) {
      if (!runsOn(s, new Date(day).getUTCDay())) continue;
      const [h, m] = s.time.split(":").map(Number);
      const t = day + (h * 60 + m) * 60_000 - DHAKA;
      if (t >= from) out.push({ at: new Date(t).toISOString(), type: s.type });
    }
  }
  return out.sort((a, b) => a.at.localeCompare(b.at));
}

/** Dhaka words for a UTC time: "Fri 25 Dec, 20:00". */
export function when(iso: string): string {
  const d = new Date(Date.parse(iso) + DHAKA);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${dayName(d)}, ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}
const dayName = (d: Date) => `${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getUTCDay()]} ${d.getUTCDate()} ${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getUTCMonth()]}`;

/** Puts an approved video in its project's next free slot after `after`; returns the time, or null when there is no slot. */
export async function schedule(env: Env, show: string, episode: string, n: number, after = Date.now() + LEAD): Promise<string | null> {
  const type = n === 0 ? "video" : "short";
  const old = await env.DB.prepare("SELECT * FROM posts WHERE episode = ? AND n = ?").bind(episode, n).first<PostRow>();
  if (old && (old.status === "uploading" || old.status === "uploaded")) return old.slot_at;
  const s = await env.DB.prepare("SELECT slots FROM shows WHERE slug = ?").bind(show).first<{ slots: string }>();
  const taken = new Set((await env.DB.prepare("SELECT slot_at FROM posts WHERE show = ? AND slot_at >= ?").bind(show, new Date(after).toISOString()).all<{ slot_at: string }>()).results.map((r) => r.slot_at));
  const t = now();
  for (const x of slotTimes(parseSlots(s?.slots), after, 180)) {
    if ((x.type !== type && x.type !== "any") || taken.has(x.at)) continue;
    const r = old
      ? await env.DB.prepare("UPDATE OR IGNORE posts SET slot_at = ?, status = 'scheduled', error = '', updated_at = ? WHERE id = ?").bind(x.at, t, old.id).run()
      : await env.DB.prepare("INSERT OR IGNORE INTO posts (show, episode, n, type, slot_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?)").bind(show, episode, n, type, x.at, t, t).run();
    if (r.meta.changes) return x.at; // otherwise someone took the slot a moment ago: try the next
  }
  return null;
}

/** Takes a video off the calendar. False when it is already on YouTube, where only YouTube Studio can remove it. */
export async function unschedule(env: Env, episode: string, n: number): Promise<boolean> {
  await env.DB.prepare("DELETE FROM posts WHERE episode = ? AND n = ? AND status IN ('scheduled','failed')").bind(episode, n).run();
  return !(await env.DB.prepare("SELECT 1 FROM posts WHERE episode = ? AND n = ?").bind(episode, n).first());
}

export const slotNote = (at: string | null) => (at ? ` Goes live ${when(at)}.` : " No posting slot is set for it: add one in the project's settings.");
export const ON_YOUTUBE = " It is already on YouTube: remove it in YouTube Studio.";

// ---------- engine side ----------

const TEXTS = `SELECT p.*, CASE WHEN p.n = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END AS title,
  CASE WHEN p.n = 0 THEN e.post_description ELSE s.description END AS description, CASE WHEN p.n = 0 THEN e.post_tags ELSE s.tags END AS tags,
  COALESCE(s.stamp, '') AS stamp, w.genre, w.language, CASE WHEN p.n = 0 THEN e.status ELSE s.status END AS decision
  FROM posts p JOIN episodes e ON e.id = p.episode JOIN shows w ON w.slug = p.show LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n AND p.n > 0`;

export async function handlePostsApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const yt = /^\/api\/youtube\/([^/]+)$/.exec(url.pathname), one = /^\/api\/posts\/(\d+)$/.exec(url.pathname);
  if (!yt && !one && url.pathname !== "/api/posts") return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const t = now();
  if (url.pathname === "/api/posts") {
    if (request.method !== "GET") return json({ error: "not found" }, 404);
    // only projects whose channel is connected on the PC are asked for, so nothing moves for the others
    const shows = (url.searchParams.get("shows") ?? "").split(",").filter((x) => SLUG.test(x)).slice(0, 50);
    const due = [], live = [];
    for (const show of shows) {
      await env.DB.prepare("UPDATE posts SET status = 'failed', error = 'The upload was cut off. Check YouTube Studio before trying again.', updated_at = ? WHERE show = ? AND status = 'uploading' AND updated_at < ?")
        .bind(t, show, new Date(Date.now() - STALE).toISOString()).run();
      // a slot that went by (PC off, channel not connected yet) moves to the next free one, so videos never go out in a burst
      const late = (await env.DB.prepare("SELECT * FROM posts WHERE show = ? AND status = 'scheduled' AND slot_at < ? ORDER BY slot_at").bind(show, t).all<PostRow>()).results;
      for (const p of late) await schedule(env, show, p.episode, p.n);
      due.push(...(await env.DB.prepare(`${TEXTS} WHERE p.show = ? AND p.status = 'scheduled' AND p.slot_at >= ? AND p.slot_at <= ? ORDER BY p.slot_at LIMIT 20`)
        .bind(show, t, new Date(Date.now() + AHEAD).toISOString()).all<any>()).results.filter((p) => p.decision === "approved"));
      live.push(...(await env.DB.prepare("SELECT id, show, youtube_id, slot_at, stats_at FROM posts WHERE show = ? AND status = 'uploaded' AND slot_at < ? ORDER BY slot_at DESC LIMIT 200").bind(show, t).all()).results);
    }
    return json({ due, live });
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let b: any;
  try { b = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!b || typeof b !== "object") return json({ error: "body must be an object" }, 400);
  if (yt) {
    if (!SLUG.test(yt[1])) return json({ error: "bad project" }, 400);
    const r = await env.DB.prepare("UPDATE shows SET yt_channel = COALESCE(?, yt_channel), yt_problem = ? WHERE slug = ?")
      .bind(typeof b.channel === "string" ? b.channel.slice(0, 100) : null, String(b.problem ?? "").slice(0, 300), yt[1]).run();
    return r.meta.changes ? json({ ok: true }) : json({ error: "no such project" }, 404);
  }
  const id = Number(one![1]);
  if (b.stats && typeof b.stats === "object") {
    const num = (k: string) => (Number.isFinite(b.stats[k]) ? Number(b.stats[k]) : null);
    await env.DB.prepare("UPDATE posts SET views = COALESCE(?, views), likes = COALESCE(?, likes), comments = COALESCE(?, comments), minutes = COALESCE(?, minutes), avg_pct = COALESCE(?, avg_pct), subs = COALESCE(?, subs), stats_at = ? WHERE id = ?")
      .bind(num("views"), num("likes"), num("comments"), num("minutes"), num("avg_pct"), num("subs"), t, id).run();
    return json({ ok: true });
  }
  // each step is allowed only from the one before it, so two copies of the uploader can never both take a video
  const from: Record<string, string> = { uploading: "scheduled", uploaded: "uploading", failed: "uploading", scheduled: "uploading" };
  if (!from[b.status]) return json({ error: "bad status" }, 400);
  if (b.status === "uploaded" && !/^[A-Za-z0-9_-]{6,20}$/.test(String(b.youtube_id ?? ""))) return json({ error: "bad youtube id" }, 400);
  const r = await env.DB.prepare("UPDATE posts SET status = ?, youtube_id = ?, error = ?, updated_at = ? WHERE id = ? AND status = ?")
    .bind(b.status, b.status === "uploaded" ? b.youtube_id : "", String(b.error ?? "").slice(0, 500), t, id, from[b.status]).run();
  return r.meta.changes ? json({ ok: true }) : json({ error: "not in that state" }, 409);
}

// ---------- team side ----------

const page = (title: string, path: string, body: string, msg: string) =>
  new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${THEME_CSS}</style></head><body>
${masthead(path)}${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${body}${FOOT}</body></html>`,
  { headers: { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" } });

const kindWord = (p: { n: number }) => (p.n === 0 ? "Full episode" : `Short ${p.n}`);
const link = (p: PostRow) => (p.youtube_id ? `<a href="https://youtu.be/${esc(p.youtube_id)}" rel="noreferrer">Open on YouTube</a>` : "");
const NAMED = `SELECT p.*, COALESCE(CASE WHEN p.n = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END, p.episode) AS title
  FROM posts p LEFT JOIN episodes e ON e.id = p.episode LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n AND p.n > 0`;

export function postCard(p: PostRow, buttons = true): string {
  const live = p.status === "uploaded" && p.slot_at <= now();
  const word = live ? "Posted" : { scheduled: "Scheduled", uploading: "Uploading", uploaded: "On YouTube, waiting", failed: "Failed" }[p.status] ?? p.status;
  const b = (act: string, label: string) => `<form method="post" action="/calendar/${p.id}/${act}"><button>${label}</button></form>`;
  const acts = !buttons ? "" : p.status === "scheduled" ? b("later", "Next slot") + b("off", "Take off") : p.status === "failed" ? b("retry", "↻ Try again") + b("off", "Take off") : "";
  return `<div class="card"><b>${esc(when(p.slot_at).split(", ")[1])}</b> <a href="/episodes/${encodeURIComponent(p.episode)}${p.n ? `#short-${p.n}` : ""}">${esc(p.title ?? p.episode)}</a>
    <span class="chip ${live ? "approved" : p.status === "failed" ? "failed" : "running"}">${word}</span><br><small class="muted">${esc(p.show)} · ${kindWord(p)}${p.error ? ` · ${esc(p.error)}` : ""}</small> ${link(p)}${acts ? `<div class="row">${acts}</div>` : ""}</div>`;
}

/** Today's posts (Dhaka day) and anything that failed, for the Today page. */
export async function todayPosts(env: Env): Promise<string> {
  const start = Math.floor((Date.now() + DHAKA) / DAY) * DAY - DHAKA;
  const rows = (await env.DB.prepare(`${NAMED} WHERE (p.slot_at >= ? AND p.slot_at < ?) OR p.status = 'failed' ORDER BY p.slot_at`)
    .bind(new Date(start).toISOString(), new Date(start + DAY).toISOString()).all<PostRow>()).results;
  return rows.map((p) => postCard(p, p.status === "failed")).join("");
}

export async function handleCalendar(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && url.pathname === "/calendar") return calendar(env, msg);
  if (request.method === "GET" && url.pathname === "/results") return results(env, msg);
  if (request.method !== "POST") return null;
  const by = who.startsWith("invite:") ? who.slice(7) : "owner";
  const log = (ref: string, note: string) => env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('post', ?, 'edit', '', ?, ?, ?)").bind(ref, note, `by ${by}`, now()).run();
  const add = /^\/calendar\/add\/([^/]+)\/(\d{1,2})$/.exec(url.pathname);
  if (add) {
    const [ep, n] = [decodeURIComponent(add[1]), Number(add[2])];
    const row = await env.DB.prepare(n === 0 ? "SELECT series, status FROM episodes WHERE id = ?1 AND ?2 = 0" : "SELECT e.series, s.status FROM shorts s JOIN episodes e ON e.id = s.episode WHERE s.episode = ?1 AND s.n = ?2")
      .bind(ep, n).first<{ series: string; status: string }>();
    if (row?.status !== "approved") return redirect("/calendar", "Approve it first.");
    const at = await schedule(env, row.series, ep, n);
    await log(`${ep}#${n}`, "scheduled");
    return redirect("/calendar", `Added.${slotNote(at)}`);
  }
  const m = /^\/calendar\/(\d+)\/(later|off|retry)$/.exec(url.pathname);
  if (!m) return null;
  const p = await env.DB.prepare("SELECT * FROM posts WHERE id = ?").bind(Number(m[1])).first<PostRow>();
  if (!p || !["scheduled", "failed"].includes(p.status)) return redirect("/calendar", "That one is already on its way to YouTube, so it can only be changed in YouTube Studio.");
  await log(`${p.episode}#${p.n}`, m[2]);
  if (m[2] === "off") {
    await unschedule(env, p.episode, p.n);
    return redirect("/calendar", "Taken off the calendar. It stays approved.");
  }
  const at = await schedule(env, p.show, p.episode, p.n, m[2] === "later" ? Date.parse(p.slot_at) + 60_000 : undefined);
  return redirect("/calendar", at ? `Moved.${slotNote(at)}` : "There is no later free slot.");
}

const SPAN = 14;
async function calendar(env: Env, msg: string): Promise<Response> {
  const start = Math.floor((Date.now() + DHAKA) / DAY) * DAY - DHAKA;
  const [posts, shows, loose] = await env.DB.batch([
    env.DB.prepare(`${NAMED} WHERE p.slot_at >= ? OR p.status = 'failed' ORDER BY p.slot_at LIMIT 300`).bind(new Date(start - 7 * DAY).toISOString()),
    env.DB.prepare("SELECT slug, name, slots, yt_channel, yt_problem FROM shows WHERE kind = 'series' AND status = 'ready' ORDER BY name"),
    env.DB.prepare(`SELECT e.id AS episode, 0 AS n, COALESCE(NULLIF(e.post_title,''), e.title) AS title FROM episodes e WHERE e.status = 'approved' AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.episode = e.id AND p.n = 0)
      UNION ALL SELECT s.episode, s.n, s.title FROM shorts s WHERE s.status = 'approved' AND NOT EXISTS (SELECT 1 FROM posts p WHERE p.episode = s.episode AND p.n = s.n) LIMIT 60`),
  ]);
  const all = posts.results as unknown as PostRow[];
  const banners = (shows.results as any[]).map((s) => s.yt_problem
    ? `<p class="msg">${esc(s.name)}: ${esc(s.yt_problem)}</p>`
    : s.yt_channel ? "" : `<p class="msg">${esc(s.name)}: YouTube is not connected yet. Approved videos keep their place here, and nothing is uploaded until it is.</p>`).join("");
  const failed = all.filter((p) => p.status === "failed");
  let days = "";
  for (let d = 0; d < SPAN; d++) {
    const from = start + d * DAY, to = from + DAY;
    const mine = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) >= from && Date.parse(p.slot_at) < to);
    const rows = mine.map((p) => ({ at: p.slot_at, html: postCard(p) }));
    for (const s of shows.results as any[]) {
      for (const x of slotTimes(parseSlots(s.slots), Math.max(from, Date.now()), 1)) {
        if (Date.parse(x.at) < to && !all.some((p) => p.show === s.slug && p.slot_at === x.at))
          rows.push({ at: x.at, html: `<p class="muted free">${esc(when(x.at).split(", ")[1])} free · ${esc(s.name)} · ${x.type === "short" ? "Short" : x.type === "video" ? "full video" : "anything"}</p>` });
      }
    }
    if (rows.length) days += `<h2>${d === 0 ? "Today" : d === 1 ? "Tomorrow" : esc(dayName(new Date(from + DHAKA)))}</h2>${rows.sort((a, b) => a.at.localeCompare(b.at)).map((r) => r.html).join("")}`;
  }
  const later = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) >= start + SPAN * DAY);
  const past = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) < start).reverse();
  const waiting = (loose.results as any[]).map((p) => `<div class="card">${esc(p.title || p.episode)} <small class="muted">${kindWord(p)}</small><form method="post" action="/calendar/add/${encodeURIComponent(p.episode)}/${p.n}"><button>Schedule</button></form></div>`).join("");
  return page("Calendar", "/calendar", `${banners}<p class="muted center">Dhaka time. Each video is uploaded up to a day early as private, and YouTube makes it public at its time. · <a href="/results">Results</a></p>
    ${failed.length ? `<h2>Failed</h2>${failed.map((p) => postCard(p)).join("")}` : ""}${days || `<p class="muted center">No posting slots yet. Add them in a project's settings.</p>`}
    ${later.length ? `<h2>Later</h2>${later.map((p) => `<p class="muted">${esc(dayName(new Date(Date.parse(p.slot_at) + DHAKA)))}</p>${postCard(p)}`).join("")}` : ""}
    ${waiting ? `<h2>Approved, not scheduled</h2>${waiting}` : ""}
    ${past.length ? `<h2>Last 7 days</h2>${past.map((p) => `<p class="muted">${esc(dayName(new Date(Date.parse(p.slot_at) + DHAKA)))}</p>${postCard(p, false)}`).join("")}` : ""}`, msg);
}

const nice = (n: number | null, d = 0) => (n === null || n === undefined ? "–" : n.toLocaleString("en-GB", { maximumFractionDigits: d }));
async function results(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`${NAMED} WHERE p.status = 'uploaded' AND p.slot_at <= ? ORDER BY COALESCE(p.views, -1) DESC LIMIT 200`).bind(now()).all<PostRow>()).results;
  const sum = (k: "views" | "minutes" | "subs") => rows.reduce((a, r) => a + (r[k] ?? 0), 0);
  const tile = (label: string, v: string) => `<div><small class="muted">${label}</small><br><b>${v}</b></div>`;
  return page("Results", "/calendar", rows.length ? `<div class="card strip">${tile("VIEWS", nice(sum("views")))}${tile("HOURS WATCHED", nice(sum("minutes") / 60, 1))}${tile("NEW SUBSCRIBERS", nice(sum("subs")))}</div>
    ${rows.map((p) => `<div class="card"><b>${esc(p.title ?? p.episode)}</b> <small class="muted">${esc(p.show)} · ${kindWord(p)} · ${esc(when(p.slot_at))}</small><br>
      ${nice(p.views)} views · ${nice(p.avg_pct)}% watched on average · ${nice(p.likes)} likes · ${nice(p.comments)} comments · ${nice(p.subs)} subscribers ${link(p)}</div>`).join("")}
    <p class="muted center">Updated every 6 hours. YouTube's watch figures run about two days behind.</p>` : `<p class="muted center">Nothing has been posted yet. Views, watch time and subscribers for each video appear here.</p>`, msg);
}
