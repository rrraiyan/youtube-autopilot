// Posting to YouTube: approving puts a video in its project's next free slot, /calendar shows the plan, and the engine
// uploads each one ahead of time as private with a go-live time, so YouTube publishes it even if the engine is not running then.
// The Google sign-in stays with the engine; nothing secret is stored here.
import { did, noteStatement } from "./activity";
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { parseSlots, Slot } from "./shows";
import { by as nameOf, esc, form, page, redirect } from "./ui";

const DHAKA = 6 * 3600_000; // no summer time in Bangladesh
const DAY = 86_400_000;
const LEAD = 30 * 60_000; // the engine needs time to upload before a slot
const AHEAD = DAY; // uploaded at most this long before going live, so there is time to change your mind
const STALE = 2 * 3600_000;
const SLUG = /^[a-z0-9][a-z0-9-]{0,60}$/;
const WEEK = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

export interface PostRow { id: number; show: string; episode: string; n: number; type: string; slot_at: string; status: string; youtube_id: string; error: string; views: number | null; likes: number | null; comments: number | null; minutes: number | null; avg_pct: number | null; subs: number | null; show_name?: string; title?: string; updated_at: string }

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

export const slotNote = (at: string | null) => (at ? ` Its posting time is ${when(at)}.` : " No posting slot is set for it: add one in the project's settings.");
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
    // only projects whose channel is connected in the engine are asked for, so nothing moves for the others
    const shows = (url.searchParams.get("shows") ?? "").split(",").filter((x) => SLUG.test(x)).slice(0, 50);
    const due = [], live = [];
    for (const show of shows) {
      const cut = await env.DB.prepare("UPDATE posts SET status = 'failed', error = 'The upload was cut off. Check YouTube Studio before trying again.', updated_at = ? WHERE show = ? AND status = 'uploading' AND updated_at < ? RETURNING *")
        .bind(t, show, new Date(Date.now() - STALE).toISOString()).all<PostRow>();
      for (const p of cut.results) await posted(env, p).run();
      // a slot that went by (engine not running, channel not connected yet) moves to the next free one, so videos never go out in a burst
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
  const r = await env.DB.prepare("UPDATE posts SET status = ?, youtube_id = ?, error = ?, updated_at = ? WHERE id = ? AND status = ? RETURNING *")
    .bind(b.status, b.status === "uploaded" ? b.youtube_id : "", String(b.error ?? "").slice(0, 500), t, id, from[b.status]).first<PostRow>();
  if (r && ["uploaded", "failed"].includes(r.status)) await posted(env, r).run();
  return r ? json({ ok: true }) : json({ error: "not in that state" }, 409);
}

/** How an upload ended, for the Activity page and the episode's own. */
const posted = (env: Env, p: PostRow) => noteStatement(env, `e:${p.episode}`, "step", p.status === "failed" ? `${kindWord(p)} didn't upload. ${p.error}`
  : `${kindWord(p)} is on YouTube. ${p.slot_at > now() ? "It goes public" : "It went public"} ${when(p.slot_at)}.`, { author: "The cloud", status: p.status });

// ---------- team side ----------

const kindWord = (p: { n: number }) => (p.n === 0 ? "Full episode" : `Short ${p.n}`);
const link = (p: PostRow) => (p.youtube_id ? `<a href="https://youtu.be/${esc(p.youtube_id)}" rel="noreferrer">Watch on YouTube</a>` : "");
const NAMED = `SELECT p.*, COALESCE(CASE WHEN p.n = 0 THEN COALESCE(NULLIF(e.post_title,''), e.title) ELSE s.title END, p.episode) AS title,
  (SELECT name FROM shows w WHERE w.slug = p.show) AS show_name FROM posts p LEFT JOIN episodes e ON e.id = p.episode LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n AND p.n > 0`;

/** One post as a row: time, title, state and what can still be changed. `day` adds the date. */
export function postCard(p: PostRow, buttons = true, day = false): string {
  const live = p.status === "uploaded" && p.slot_at <= now();
  const word = live ? "Posted" : { scheduled: "Scheduled", uploading: "Uploading", uploaded: "On YouTube, waiting", failed: "Failed" }[p.status] ?? p.status;
  const b = (act: string, label: string) => form(`/calendar/${p.id}/${act}`, label);
  const acts = !buttons ? "" : p.status === "scheduled" ? b("later", "Next slot") + b("off", "Take off") : p.status === "failed" ? b("retry", "Try again") + b("off", "Take off") : "";
  const [date, time] = when(p.slot_at).split(", ");
  return `<div class="item"><span class="when">${day ? `<small>${esc(date)}</small><br>` : ""}${esc(time)}</span><div class="body"><a class="t" href="/episodes/${encodeURIComponent(p.episode)}${p.n ? `#short-${p.n}` : ""}">${esc(p.title ?? p.episode)}</a><br>
    <small>${esc(p.show_name ?? p.show)} · ${kindWord(p)}</small>${p.error ? `<br><small class="bad">${esc(p.error)}</small>` : ""}<br><span class="chip ${live ? "approved" : p.status === "failed" ? "failed" : p.status === "uploading" ? "running" : ""}">${word}</span> ${link(p)}${acts ? `<div class="row">${acts}</div>` : ""}</div></div>`;
}

/** Anything that failed, then the next posts, for Home. */
export async function comingPosts(env: Env): Promise<string> {
  const start = Math.floor((Date.now() + DHAKA) / DAY) * DAY - DHAKA;
  const rows = (await env.DB.prepare(`${NAMED} WHERE p.slot_at >= ? OR p.status = 'failed' ORDER BY p.status <> 'failed', p.slot_at LIMIT 5`).bind(new Date(start).toISOString()).all<PostRow>()).results;
  return rows.map((p) => postCard(p, p.status === "failed", true)).join("");
}

export async function handleCalendar(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && url.pathname === "/calendar") return calendar(env, msg);
  if (request.method === "GET" && url.pathname === "/results") return results(env, msg);
  if (request.method !== "POST") return null;
  const by = nameOf(who);
  const log = (ref: string, note: string, text: string) => env.DB.batch([did(env, `e:${ref.replace(/#\d+$/, "")}`, who, text), env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('post', ?, 'edit', '', ?, ?, ?)").bind(ref, note, `by ${by}`, now())]);
  const add = /^\/calendar\/add\/([^/]+)\/(\d{1,2})$/.exec(url.pathname);
  if (add) {
    const [ep, n] = [decodeURIComponent(add[1]), Number(add[2])];
    const row = await env.DB.prepare(n === 0 ? "SELECT series, status FROM episodes WHERE id = ?1 AND ?2 = 0" : "SELECT e.series, s.status FROM shorts s JOIN episodes e ON e.id = s.episode WHERE s.episode = ?1 AND s.n = ?2")
      .bind(ep, n).first<{ series: string; status: string }>();
    if (row?.status !== "approved") return redirect("/calendar", "Approve it first.");
    const at = await schedule(env, row.series, ep, n);
    await log(`${ep}#${n}`, "scheduled", `${kindWord({ n })} added to the schedule.${at ? slotNote(at) : ""}`);
    return redirect("/calendar", `Added.${slotNote(at)}`);
  }
  const m = /^\/calendar\/(\d+)\/(later|off|retry)$/.exec(url.pathname);
  if (!m) return null;
  const p = await env.DB.prepare("SELECT * FROM posts WHERE id = ?").bind(Number(m[1])).first<PostRow>();
  if (!p || !["scheduled", "failed"].includes(p.status)) return redirect("/calendar", "That one is already on its way to YouTube, so it can only be changed in YouTube Studio.");
  await log(`${p.episode}#${p.n}`, m[2], `${kindWord(p)} ${{ later: "moved to a later time", off: "taken off the schedule", retry: "set to upload again" }[m[2]]}.`);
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
  const linkless = (shows.results as any[]).filter((s) => !s.yt_problem && !s.yt_channel).map((s) => s.name);
  const banners = (shows.results as any[]).filter((s) => s.yt_problem).map((s) => `<p class="msg warn">${esc(s.name)}: ${esc(s.yt_problem)}</p>`).join("")
    + (linkless.length ? `<p class="msg">YouTube is not connected yet for ${esc(linkless.join(" and "))}. Approved videos keep their place here, and nothing is uploaded until it is.</p>` : "");
  const failed = all.filter((p) => p.status === "failed");
  let days = "";
  const free: { at: string; show: string; type: string }[] = [];
  for (let d = 0; d < SPAN; d++) {
    const from = start + d * DAY, to = from + DAY;
    const mine = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) >= from && Date.parse(p.slot_at) < to);
    if (mine.length) days += `<h2>${d === 0 ? "Today" : d === 1 ? "Tomorrow" : esc(dayName(new Date(from + DHAKA)))}</h2><div class="list">${mine.map((p) => postCard(p)).join("")}</div>`;
    for (const s of shows.results as any[]) {
      for (const x of slotTimes(parseSlots(s.slots), Math.max(from, Date.now()), 1)) {
        if (Date.parse(x.at) < to && !all.some((p) => p.show === s.slug && p.slot_at === x.at)) free.push({ at: x.at, show: s.name, type: x.type });
      }
    }
  }
  const next = free.sort((a, b) => a.at.localeCompare(b.at)).slice(0, 5).map((f) => { const [date, time] = when(f.at).split(", ");
    return `<div class="item"><span class="when"><small>${esc(date)}</small><br>${esc(time)}</span><div class="body">${f.type === "short" ? "A Short" : f.type === "video" ? "A full video" : "Anything ready"}<br><small>${esc(f.show)}</small></div></div>`; }).join("");
  const later = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) >= start + SPAN * DAY);
  const past = all.filter((p) => p.status !== "failed" && Date.parse(p.slot_at) < start).reverse();
  const waiting = (loose.results as any[]).map((p) => `<div class="item"><div class="body"><a class="t" href="/episodes/${encodeURIComponent(p.episode)}">${esc(p.title || p.episode)}</a><br><small>${kindWord(p)}</small></div>${form(`/calendar/add/${encodeURIComponent(p.episode)}/${p.n}`, "Schedule")}</div>`).join("");
  const box = (rows: string) => `<div class="list">${rows}</div>`;
  return page("Schedule", "/calendar", `<p class="lead">When each approved video goes public, in Dhaka time. It is uploaded up to a day early as private, so you can still change your mind.</p>${banners}
    ${failed.length ? `<h2>Needs a hand</h2>${box(failed.map((p) => postCard(p, true, true)).join(""))}` : ""}
    ${waiting ? `<h2>Approved, not scheduled</h2>${box(waiting)}` : ""}
    ${days || (next ? `<p class="muted">Nothing is scheduled yet. Approve a video and it takes the next free time below.</p>` : `<p class="muted">No posting times yet. Add them in a show's settings.</p>`)}
    ${later.length ? `<h2>Later</h2>${box(later.map((p) => postCard(p, true, true)).join(""))}` : ""}
    ${next ? `<h2>Next free times</h2><div class="list">${next}</div>` : ""}
    ${past.length ? `<h2>Last 7 days</h2>${box(past.map((p) => postCard(p, false, true)).join(""))}` : ""}`, { msg });
}

const nice = (n: number | null, d = 0) => (n === null || n === undefined ? "–" : n.toLocaleString("en-GB", { maximumFractionDigits: d }));
async function results(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`${NAMED} WHERE p.status = 'uploaded' AND p.slot_at <= ? ORDER BY COALESCE(p.views, -1) DESC LIMIT 200`).bind(now()).all<PostRow>()).results;
  const sum = (k: "views" | "minutes" | "subs") => rows.reduce((a, r) => a + (r[k] ?? 0), 0);
  const tile = (label: string, v: string) => `<div><small>${label}</small><br><b>${v}</b></div>`;
  const most = Math.max(1, ...rows.map((r) => r.views ?? 0));
  return page("Results", "/results", rows.length ? `<p class="lead">How the posted videos are doing, best first. These numbers also shape the next episode ideas.</p>
    <div class="card facts">${tile("Views", nice(sum("views")))}${tile("Hours watched", nice(sum("minutes") / 60, 1))}${tile("New subscribers", nice(sum("subs")))}${tile("Videos posted", nice(rows.length))}</div>
    <h2>Every video</h2><div class="list">${rows.map((p) => `<div class="item"><div class="body"><a class="t" href="/episodes/${encodeURIComponent(p.episode)}${p.n ? `#short-${p.n}` : ""}">${esc(p.title ?? p.episode)}</a><br><small>${esc(p.show_name ?? p.show)} · ${kindWord(p)} · ${esc(when(p.slot_at))}</small>
      <div class="bar" style="width:${Math.round(((p.views ?? 0) / most) * 100)}%"></div><b>${nice(p.views)} views</b> <small>· ${nice(p.avg_pct)}% watched on average · ${nice(p.likes)} likes · ${nice(p.comments)} comments · ${nice(p.subs)} subscribers</small><br>${link(p)}</div></div>`).join("")}</div>
    <p class="foot">Updated through the day. YouTube's watch figures run about two days behind.</p>` : `<p class="lead">Views, watch time and new subscribers for every video you post.</p><div class="card"><h3>Nothing has been posted yet</h3><p class="muted">Create a video, approve it, and it goes out at its posting time. Its numbers then appear here.</p><a class="btn main" href="/new">Create a video</a></div>`, { msg });
}
