// Shows: one folder per series, grouped by genre. Anyone signed in can start a new show from a name, a genre, a premise
// and a few lines about the characters; the PC builds it (Claude writes the bible and cast, the painter draws everyone)
// and sends back small preview pictures. Explainers are Raiyan's and stay on his pages.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { EpisodeRow, pcStatus, runCard, STATUS_WORDS, steps } from "./episodes";
import { queueEpisode } from "./studio";
import { esc } from "./pages";
import { CSP, FOOT, masthead, THEME_CSS } from "./theme";

export const GENRES: [string, string][] = [["comedy", "Comedy"], ["horror", "Horror"], ["thriller", "Thriller"], ["psychological", "Psychological"], ["drama", "Drama"]];
const DEFAULT_SLOTS = JSON.stringify([{ days: "daily", time: "13:00", type: "short" }, { days: "daily", time: "21:00", type: "short" }, { days: "fri", time: "20:00", type: "video" }]);
const SHOW_STATUS = ["queued", "building", "painting", "ready", "failed"];
const SLUG = /^[a-z0-9][a-z0-9-]{1,60}$/;
const MEDIA_MAX = 400_000; // characters of a data: URL (about 300 kB of picture)

export interface ShowRow { yt_channel?: string; kind?: string; youtube?: string; slots?: string; settings_dirty?: number; ideas_wanted?: number; ideas_at?: string; slug: string; name: string; genre: string; language: string; premise: string; characters: string; look: string; status: string; detail: string; created_by: string; created_at: string; updated_at: string }

const page = (title: string, path: string, body: string, msg = "", status = 200) =>
  new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${THEME_CSS}</style></head><body>
${masthead(path)}${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${body}${FOOT}</body></html>`,
  { status, headers: { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" } });
const redirect = (path: string, msg = "") =>
  new Response(null, { status: 303, headers: { location: msg ? `${path}${path.includes("?") ? "&" : "?"}msg=${encodeURIComponent(msg)}` : path, "cache-control": "no-store" } });
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const by = (who: string) => (who.startsWith("invite:") ? who.slice(7) : "owner");
const genreLabel = (g: string) => GENRES.find(([k]) => k === g)?.[1] ?? g;
const SHOW_WORDS: Record<string, string> = { queued: "Queued", building: "Writing the show", painting: "Painting the cast", ready: "Ready", failed: "Failed" };

export function slugify(name: string): string {
  return name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50) || "show";
}

// ---------- engine API ----------

export async function handleShowsApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/api\/shows(?:\/([^/]+))?(\/media|\/context|\/ideas)?$/.exec(url.pathname);
  if (!m) return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const slug = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !slug) {
    return json({ shows: (await env.DB.prepare("SELECT * FROM shows ORDER BY created_at").all()).results });
  }
  if (!SLUG.test(slug)) return json({ error: "bad show" }, 400);
  if (request.method === "GET" && m[2] === "/context") {
    const [eps, comments, ideas, posted] = await env.DB.batch([
      env.DB.prepare("SELECT id, title, brief, status, created_at FROM episodes WHERE series = ? ORDER BY created_at").bind(slug),
      env.DB.prepare("SELECT c.episode, c.author, c.text, c.created_at FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? ORDER BY c.id").bind(slug),
      env.DB.prepare("SELECT title, pitch, status FROM show_ideas WHERE show = ? ORDER BY id DESC LIMIT 30").bind(slug),
      env.DB.prepare("SELECT p.episode, p.n, p.views, p.avg_pct, p.subs, s.title FROM posts p LEFT JOIN shorts s ON s.episode = p.episode AND s.n = p.n WHERE p.show = ? AND p.views IS NOT NULL ORDER BY p.n").bind(slug),
    ]);
    const seen = new Map<string, string[]>();
    for (const p of posted.results as any[]) seen.set(p.episode, [...(seen.get(p.episode) ?? []),
      `${p.n === 0 ? "full episode" : `Short "${p.title ?? p.n}"`}: ${p.views} views${p.avg_pct === null ? "" : `, ${Math.round(p.avg_pct)}% watched`}${p.subs === null ? "" : `, ${p.subs} new subscribers`}`]);
    const byEp = new Map<string, any[]>();
    for (const c of comments.results as any[]) byEp.set(c.episode, [...(byEp.get(c.episode) ?? []), { author: c.author, text: c.text }]);
    return json({ episodes: (eps.results as any[]).map((e) => ({ ...e, comments: byEp.get(e.id) ?? [], results: (seen.get(e.id) ?? []).join("; ") })), ideas: ideas.results });
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any;
  try { body = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be an object" }, 400);
  const t = now();
  if (m[2] === "/ideas") {
    const ideas = Array.isArray(body.ideas) ? body.ideas : null;
    if (!ideas || !ideas.length || ideas.length > 8 || ideas.some((i: any) => typeof i?.title !== "string" || typeof i?.pitch !== "string" || !i.title.trim() || !i.pitch.trim())) {
      return json({ error: "ideas must be 1 to 8 items with a title and a pitch" }, 400);
    }
    await env.DB.batch([
      env.DB.prepare("DELETE FROM show_ideas WHERE show = ? AND status = 'new'").bind(slug),
      ...ideas.map((i: any) => env.DB.prepare("INSERT INTO show_ideas (show, title, pitch, why, created_at) VALUES (?,?,?,?,?)")
        .bind(slug, i.title.slice(0, 200), i.pitch.slice(0, 1500), String(i.why ?? "").slice(0, 600), t)),
      env.DB.prepare("UPDATE shows SET ideas_wanted = 0, ideas_at = ? WHERE slug = ?").bind(t, slug),
    ]);
    return json({ ok: true });
  }
  if (m[2] === "/media") {
    if (!["character", "place"].includes(body.kind) || typeof body.name !== "string" || !/^[a-z0-9_-]{1,40}$/.test(body.name)) return json({ error: "bad media" }, 400);
    if (typeof body.data !== "string" || !/^data:image\/(jpeg|png|webp);base64,[A-Za-z0-9+/=]+$/.test(body.data) || body.data.length > MEDIA_MAX) return json({ error: "bad picture" }, 400);
    await env.DB.prepare("INSERT INTO show_media (show, kind, name, data, updated_at) VALUES (?,?,?,?,?) ON CONFLICT(show, kind, name) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at")
      .bind(slug, body.kind, body.name, body.data, t).run();
    return json({ ok: true });
  }
  if (body.settings_taken === true) {
    await env.DB.prepare("UPDATE shows SET settings_dirty = 0 WHERE slug = ?").bind(slug).run();
    return json({ ok: true });
  }
  if (body.status !== undefined && !SHOW_STATUS.includes(body.status)) return json({ error: "bad status" }, 400);
  if (body.genre !== undefined && !GENRES.some(([k]) => k === body.genre)) return json({ error: "bad genre" }, 400);
  const old = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  const row: ShowRow = old ? { ...old } : { slug, name: slug, genre: "drama", language: "bangla", premise: "", characters: "", look: "", status: "ready", detail: "", created_by: "engine", created_at: t, updated_at: t };
  for (const k of ["name", "genre", "language", "premise", "characters", "look", "status", "detail"] as const) {
    if (typeof body[k] === "string") row[k] = body[k].slice(0, 4000);
  }
  row.updated_at = t;
  const wantIdeas = row.status === "ready" && old?.status !== "ready" ? 1 : (old?.ideas_wanted ?? 0);
  await env.DB.prepare(`INSERT INTO shows (slug, name, genre, language, premise, characters, look, status, detail, created_by, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(slug) DO UPDATE SET name=excluded.name, genre=excluded.genre, language=excluded.language,
    premise=excluded.premise, characters=excluded.characters, look=excluded.look, status=excluded.status, detail=excluded.detail, updated_at=excluded.updated_at`)
    .bind(row.slug, row.name, row.genre, row.language, row.premise, row.characters, row.look, row.status, row.detail, row.created_by, row.created_at, row.updated_at).run();
  if (!old) await env.DB.prepare("UPDATE shows SET slots = ? WHERE slug = ?").bind(DEFAULT_SLOTS, slug).run();
  if (wantIdeas) await env.DB.prepare("UPDATE shows SET ideas_wanted = 1 WHERE slug = ?").bind(slug).run();
  return json({ ok: true });
}

// ---------- pages ----------

export async function handleShowPages(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  if (path === "/shows" || path.startsWith("/shows/")) {  // old links
    return new Response(null, { status: 301, headers: { location: path.replace(/^\/shows/, "/projects") + url.search } });
  }
  if (path === "/projects" && request.method === "GET") return list(env, msg);
  const st = /^\/projects\/([a-z0-9-]+)\/settings$/.exec(path);
  if (st && request.method === "GET") return settingsPage(env, st[1], msg);
  if (st && request.method === "POST") return saveSettings(request, env, st[1]);
  if (path === "/projects/new" && request.method === "GET") return newShow(msg, url.searchParams.get("genre") ?? "");
  if (path === "/projects/new" && request.method === "POST") return createShow(request, env, who);
  const m = /^\/projects\/([a-z0-9-]+)$/.exec(path);
  if (m && request.method === "GET") return showPage(env, m[1], msg);
  const a = /^\/projects\/([a-z0-9-]+)\/ideas(?:\/(\d+)\/(start|dismiss))?$/.exec(path);
  if (a && request.method === "POST") return ideaAction(env, a[1], a[2] ? Number(a[2]) : 0, a[3] ?? "ask", who);
  return null;
}

async function list(env: Env, msg: string): Promise<Response> {
  const [shows, media, eps] = await env.DB.batch([
    env.DB.prepare("SELECT * FROM shows ORDER BY updated_at DESC"),
    env.DB.prepare("SELECT show, data FROM show_media WHERE kind = 'character' GROUP BY show"),
    env.DB.prepare("SELECT series, COUNT(*) AS n, SUM(status = 'awaiting_approval') AS waiting FROM episodes GROUP BY series"),
  ]);
  const cover = new Map((media.results as any[]).map((r) => [r.show, r.data]));
  const counts = new Map((eps.results as any[]).map((r) => [r.series, r]));
  const rows = shows.results as unknown as ShowRow[];
  const card = (s: ShowRow) => {
    const c: any = counts.get(s.slug);
    const line = s.kind === "explainers" ? "Raiyan's channel" : c ? `${c.n} episode${c.n === 1 ? "" : "s"}${c.waiting ? ` · ${c.waiting} to approve` : ""}` : "No episodes yet";
    return `<a class="card showcard" href="/projects/${esc(s.slug)}">${cover.get(s.slug) ? `<img src="${esc(cover.get(s.slug))}" alt="">` : `<span class="glyph">${s.kind === "explainers" ? "✎" : "✦"}</span>`}
      <b>${esc(s.name)}</b><small class="muted">${esc(s.kind === "explainers" ? "Explainers" : genreLabel(s.genre))} · ${esc(line)}</small>
      ${s.status === "ready" ? "" : `<span class="chip ${s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span>`}</a>`;
  };
  const series = rows.filter((s) => (s.kind ?? "series") === "series");
  const others = rows.filter((s) => s.kind === "explainers");
  const body = `<p class="center muted">Each project has its own look, characters, YouTube channel and posting times.</p>
    <h2>Story series</h2><div class="shelfgrid">${series.map(card).join("")}<a class="card showcard add" href="/projects/new"><b>+ New series</b><small>comedy · horror · thriller · psychological · drama</small></a></div>
    <h2>Explainers</h2><div class="shelfgrid">${others.map(card).join("")}</div>
    <h2>Brand campaigns</h2><p class="center muted">Coming later: a client's brand, products and campaign videos as a project.</p>`;
  return page("Projects", "/projects", body, msg);
}

function newShow(msg: string, g: string): Response {
  const options = GENRES.map(([k, l]) => `<option value="${k}"${k === g ? " selected" : ""}>${l}</option>`).join("");
  return page("New series", "/projects", `<form method="post" action="/projects/new">
    <label>Name<input type="text" name="name" required maxlength="80" placeholder="e.g. Night Guard"></label>
    <label>Genre<select name="genre">${options}</select></label>
    <label>Language<select name="language"><option value="bangla">Bangla</option><option value="english">English</option></select></label>
    <label>The basic story<textarea name="premise" required maxlength="3000" rows="4" placeholder="A night guard at an old Tejgaon factory starts hearing the machines run after midnight."></textarea></label>
    <label>Characters, a line each (optional: the writers invent the rest)<textarea name="characters" maxlength="3000" rows="4" placeholder="Rafi, 30s, the guard, nervous, sends money home&#10;Mina, his sister, nurse, does not believe in ghosts"></textarea></label>
    <label>Look (optional)<input type="text" name="look" maxlength="300" placeholder="Leave empty for the genre's look"></label>
    <button class="big">Create the show</button></form>
    <p class="muted" style="text-align:center">The PC writes the show's rules and cast, then paints every character. Their pictures appear here for you to check.</p>`, msg);
}

async function createShow(request: Request, env: Env, who: string): Promise<Response> {
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect("/projects/new", "That did not send. Try again."); }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const name = get("name", 80), premise = get("premise", 3000), genre = get("genre", 20), language = get("language", 10) === "english" ? "english" : "bangla";
  if (!name || !premise) return redirect("/projects/new", "A show needs a name and a basic story.");
  if (!GENRES.some(([k]) => k === genre)) return redirect("/projects/new", "Pick a genre.");
  let slug = slugify(name);
  for (let i = 2; await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?").bind(slug).first(); i++) slug = `${slugify(name)}-${i}`;
  const t = now();
  await env.DB.prepare(`INSERT INTO shows (slug, name, genre, language, premise, characters, look, status, detail, created_by, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,'queued','Waiting for the PC.',?,?,?)`).bind(slug, name, genre, language, premise, get("characters", 3000), get("look", 300), by(who), t, t).run();
  await env.DB.prepare("UPDATE shows SET slots = ? WHERE slug = ?").bind(DEFAULT_SLOTS, slug).run();
  return redirect(`/projects/${slug}`, "Show created. The PC starts building it within a minute.");
}

async function showPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return page("Not found", "/projects", `<p><a href="/projects">Back to projects</a></p>`, msg, 404);
  if (s.kind === "explainers") return explainersPage(env, s, msg);
  const [media, eps, ideas, counts] = await env.DB.batch([
    env.DB.prepare("SELECT kind, name, data FROM show_media WHERE show = ? ORDER BY kind, name").bind(slug),
    env.DB.prepare("SELECT e.*, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE series = ? ORDER BY created_at DESC LIMIT 50").bind(slug),
    env.DB.prepare("SELECT * FROM show_ideas WHERE show = ? AND status = 'new' ORDER BY id").bind(slug),
    env.DB.prepare("SELECT c.episode, COUNT(*) AS n FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? GROUP BY c.episode").bind(slug),
  ]);
  const commentCount = new Map((counts.results as any[]).map((r) => [r.episode, r.n]));
  const pics = (kind: string) => (media.results as any[]).filter((r) => r.kind === kind)
    .map((r) => `<figure class="${kind}"><img src="${esc(r.data)}" alt="${esc(r.name)}"><figcaption>${esc(r.name.replace(/_/g, " "))}</figcaption></figure>`).join("");
  const cast = pics("character"), places = pics("place");
  const pc = await pcStatus(env);
  const episodes = (eps.results as unknown as EpisodeRow[]).map((e) => {
    const n = commentCount.get(e.id) ?? 0;
    return runCard(e, pc.online, `<br><small><a href="/episodes/${encodeURIComponent(e.id)}">${n ? `${n} comment${n === 1 ? "" : "s"}` : "No comments yet"} · open to watch and comment</a></small>`);
  }).join("");
  const ready = s.status === "ready";
  const base = `/projects/${esc(s.slug)}`;
  const ideaCards = (ideas.results as any[]).map((i) => `<div class="card idea"><b>${esc(i.title)}</b><p>${esc(i.pitch)}</p>${i.why ? `<small class="muted">${esc(i.why)}</small>` : ""}
    <div class="row"><form method="post" action="${base}/ideas/${i.id}/start"><button>Start this episode</button></form>
    <form method="post" action="${base}/ideas/${i.id}/dismiss"><button>Not this one</button></form></div></div>`).join("");
  const thinking = s.ideas_wanted ? `<p class="msg">Claude is thinking up the next episodes from the story so far and your comments. They appear here in a few minutes.</p>` : "";
  const ideasBlock = ready ? `<h2>Next episode ideas</h2>${thinking}${ideaCards || (thinking ? "" : `<p class="muted">No ideas waiting.</p>`)}
    <form method="post" action="${base}/ideas"><button>${ideaCards ? "Suggest different ideas" : "Suggest ideas"}</button></form>` : "";
  const start = ready ? `<h2>Your own idea</h2><form method="post" action="/new"><input type="hidden" name="kind" value="story"><input type="hidden" name="show" value="${esc(s.slug)}">
    <textarea name="brief" rows="3" required maxlength="2000" placeholder="What happens in this one?"></textarea><button class="big">Start episode</button></form>`
    : `<p class="msg">${esc(SHOW_WORDS[s.status] ?? s.status)}. ${esc(s.detail)}</p>`;
  return page(s.name, "/projects", `<p style="text-align:center"><span class="chip">${esc(genreLabel(s.genre))}</span><span class="chip">${esc(s.language)}</span>
    <span class="chip ${ready ? "approved" : s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span></p>
    ${projectStrip(s)}
    <div class="card"><small class="muted">THE STORY</small><p>${esc(s.premise)}</p>${s.characters ? `<small class="muted">CHARACTER NOTES</small><p style="white-space:pre-wrap">${esc(s.characters)}</p>` : ""}</div>
    <h2>Episodes</h2>${episodes || `<p class="muted">None yet.</p>`}
    ${ideasBlock}${start}
    <h2>Cast</h2>${cast ? `<div class="gallery">${cast}</div>` : `<p class="muted">Pictures appear when the cast is painted.</p>`}
    ${places ? `<h2>Places</h2><div class="gallery wide">${places}</div>` : ""}`, msg);
}

async function ideaAction(env: Env, slug: string, id: number, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT status FROM shows WHERE slug = ?").bind(slug).first<{ status: string }>();
  if (!s) return redirect("/projects", "That show is not here.");
  const base = `/projects/${slug}`;
  if (action === "ask") {
    await env.DB.prepare("UPDATE shows SET ideas_wanted = 1 WHERE slug = ?").bind(slug).run();
    return redirect(base, "Asked for new ideas. They appear here in a few minutes.");
  }
  const idea = await env.DB.prepare("SELECT * FROM show_ideas WHERE id = ? AND show = ? AND status = 'new'").bind(id, slug).first<any>();
  if (!idea) return redirect(base, "That idea is gone.");
  if (action === "dismiss") {
    await env.DB.prepare("UPDATE show_ideas SET status = 'dismissed' WHERE id = ?").bind(id).run();
    return redirect(base, "Idea set aside.");
  }
  if (s.status !== "ready") return redirect(base, "The show is not ready yet.");
  const epId = await queueEpisode(env, slug, `${idea.title}\n${idea.pitch}`, by(who));
  await env.DB.prepare("UPDATE show_ideas SET status = 'used' WHERE id = ?").bind(id).run();
  return redirect(`/episodes/${epId}`, "Started. The writers' room picks it up within a minute.");
}

// ---------- project settings ----------

export interface Slot { days: string; time: string; type: string }
const DAYS: [string, string][] = [["daily", "Every day"], ["weekdays", "Sun to Thu"], ["weekend", "Fri and Sat"], ["sat", "Saturday"], ["sun", "Sunday"], ["mon", "Monday"], ["tue", "Tuesday"], ["wed", "Wednesday"], ["thu", "Thursday"], ["fri", "Friday"]];
const TYPES: [string, string][] = [["short", "a Short"], ["video", "a full video"], ["any", "anything ready"]];
const SLOT_ROWS = 6;

export function parseSlots(raw: string | undefined): Slot[] {
  try {
    const v = JSON.parse(raw || "[]");
    return Array.isArray(v) ? v.filter((x) => x && DAYS.some(([k]) => k === x.days) && /^([01]\d|2[0-3]):[0-5]\d$/.test(x.time) && TYPES.some(([k]) => k === x.type)) : [];
  } catch { return []; }
}

const slotWords = (x: Slot) => `${DAYS.find(([k]) => k === x.days)?.[1]} at ${x.time}: ${TYPES.find(([k]) => k === x.type)?.[1]}`;

function projectStrip(s: ShowRow): string {
  const slots = parseSlots(s.slots);
  return `<div class="card strip"><div><small class="muted">YOUTUBE</small><br>${s.yt_channel ? `${esc(s.yt_channel)} ✓` : `${s.youtube ? esc(s.youtube) + " · " : ""}<span class="muted">not connected</span>`}</div>
    <div><small class="muted">POSTING (DHAKA TIME)</small><br>${slots.length ? slots.map((x) => esc(slotWords(x))).join("<br>") : `<span class="muted">No slots</span>`}</div>
    <div><a class="pill" href="/projects/${esc(s.slug)}/settings">⚙ Settings</a></div></div>`;
}

async function explainersPage(env: Env, s: ShowRow, msg: string): Promise<Response> {
  const [topics, videos] = await env.DB.batch([
    env.DB.prepare("SELECT status, COUNT(*) AS n FROM topics GROUP BY status"),
    env.DB.prepare("SELECT status, COUNT(*) AS n FROM videos GROUP BY status"),
  ]);
  const tally = (r: any[]) => r.map((x) => `${x.n} ${esc(String(x.status).replace(/_/g, " "))}`).join(" · ") || "none yet";
  return page(s.name, "/projects", `${projectStrip(s)}
    <div class="card"><p>${esc(s.premise)}</p><p><b>Topics:</b> ${tally(topics.results as any[])}<br><b>Videos:</b> ${tally(videos.results as any[])}</p>
    <div class="row"><a class="pill" href="/topics">Topics</a><a class="pill" href="/videos">Videos</a><a class="pill" href="/settings">Engine settings</a><a class="pill" href="/new?kind=explainer">✦ New explainer</a></div></div>
    <p class="muted center">The explainer engine is Raiyan's; these pages are his, unchanged.</p>`, msg);
}

async function settingsPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return page("Not found", "/projects", `<p><a href="/projects">Back to projects</a></p>`, msg, 404);
  const slots = parseSlots(s.slots);
  const sel = (name: string, opts: [string, string][], v: string, blank = false) =>
    `<select name="${name}">${blank ? `<option value="">(none)</option>` : ""}${opts.map(([k, l]) => `<option value="${k}"${k === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
  const rows = Array.from({ length: SLOT_ROWS }, (_, i) => {
    const x = slots[i];
    return `<div class="slot">${sel(`days${i}`, DAYS, x?.days ?? "", true)}<input type="time" name="time${i}" value="${esc(x?.time ?? "")}">${sel(`type${i}`, TYPES, x?.type ?? "short")}</div>`;
  }).join("");
  const series = (s.kind ?? "series") === "series";
  return page(`${s.name}: settings`, "/projects", `<form method="post" action="/projects/${esc(s.slug)}/settings">
    <label>Name<input type="text" name="name" required maxlength="80" value="${esc(s.name)}"></label>
    ${series ? `<label>Look (every new picture is painted in this style)<textarea name="look" rows="3" maxlength="300">${esc(s.look)}</textarea></label>
    <label>Language<select name="language"><option value="bangla"${s.language === "bangla" ? " selected" : ""}>Bangla</option><option value="english"${s.language === "english" ? " selected" : ""}>English</option></select></label>` : ""}
    <label>YouTube channel (its name or @handle; connecting it comes with posting)<input type="text" name="youtube" maxlength="100" value="${esc(s.youtube ?? "")}" placeholder="@yourchannel"></label>
    <h2>Posting times (Dhaka)</h2><p class="muted">${series ? "Approved videos fill these slots in order. Leave a row on (none) to remove it." : "Explainers are still uploaded by hand, so these times are only a plan: nothing is posted from them yet."}</p>${rows}
    <button class="big">Save</button></form><p class="center"><a href="/projects/${esc(s.slug)}">Back to the project</a></p>`, msg);
}

async function saveSettings(request: Request, env: Env, slug: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return redirect("/projects", "That project is not here.");
  let f: FormData;
  try { f = await request.formData(); } catch { return redirect(`/projects/${slug}/settings`, "That did not send. Try again."); }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const name = get("name", 80) || s.name;
  const series = (s.kind ?? "series") === "series";
  const look = series ? get("look", 300) || s.look : s.look;
  const language = series ? (get("language", 10) === "english" ? "english" : "bangla") : s.language;
  const slots = parseSlots(JSON.stringify(Array.from({ length: SLOT_ROWS }, (_, i) => ({ days: get(`days${i}`, 10), time: get(`time${i}`, 5), type: get(`type${i}`, 10) }))));
  const half = Array.from({ length: SLOT_ROWS }, (_, i) => i).filter((i) => !!get(`days${i}`, 10) !== !!get(`time${i}`, 5)).map((i) => i + 1);
  const note = half.length ? ` Posting row ${half.join(" and ")} was left out: it needs both a day and a time.` : "";
  const dirty = series && (name !== s.name || look !== s.look || language !== s.language) ? 1 : (s.settings_dirty ?? 0);
  await env.DB.prepare("UPDATE shows SET name = ?, look = ?, language = ?, youtube = ?, slots = ?, settings_dirty = ?, updated_at = ? WHERE slug = ?")
    .bind(name, look, language, get("youtube", 100), JSON.stringify(slots), dirty, now(), slug).run();
  return redirect(`/projects/${slug}`, `${dirty && series ? "Saved. The PC updates the show folder within a minute; new pictures use the new look." : "Saved."}${note}`);
}
