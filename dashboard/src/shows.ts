// Shows: one folder per series, grouped by genre. Anyone signed in can start a new show from a name, a genre, a premise
// and a few lines about the characters; the PC builds it (Claude writes the bible and cast, the painter draws everyone)
// and sends back small preview pictures. Explainers are Raiyan's and stay on his pages.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { EpisodeRow, STATUS_WORDS, steps } from "./episodes";
import { queueEpisode } from "./studio";
import { esc } from "./pages";
import { CSP, FOOT, masthead, THEME_CSS } from "./theme";

export const GENRES: [string, string][] = [["comedy", "Comedy"], ["horror", "Horror"], ["thriller", "Thriller"], ["psychological", "Psychological"], ["drama", "Drama"]];
const SHOW_STATUS = ["queued", "building", "painting", "ready", "failed"];
const SLUG = /^[a-z0-9][a-z0-9-]{1,60}$/;
const MEDIA_MAX = 400_000; // characters of a data: URL (about 300 kB of picture)

export interface ShowRow { ideas_wanted?: number; ideas_at?: string; slug: string; name: string; genre: string; language: string; premise: string; characters: string; look: string; status: string; detail: string; created_by: string; created_at: string; updated_at: string }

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
    const [eps, comments, ideas] = await env.DB.batch([
      env.DB.prepare("SELECT id, title, brief, status, created_at FROM episodes WHERE series = ? ORDER BY created_at").bind(slug),
      env.DB.prepare("SELECT c.episode, c.author, c.text, c.created_at FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? ORDER BY c.id").bind(slug),
      env.DB.prepare("SELECT title, pitch, status FROM show_ideas WHERE show = ? ORDER BY id DESC LIMIT 30").bind(slug),
    ]);
    const byEp = new Map<string, any[]>();
    for (const c of comments.results as any[]) byEp.set(c.episode, [...(byEp.get(c.episode) ?? []), { author: c.author, text: c.text }]);
    return json({ episodes: (eps.results as any[]).map((e) => ({ ...e, comments: byEp.get(e.id) ?? [] })), ideas: ideas.results });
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
  if (wantIdeas) await env.DB.prepare("UPDATE shows SET ideas_wanted = 1 WHERE slug = ?").bind(slug).run();
  return json({ ok: true });
}

// ---------- pages ----------

export async function handleShowPages(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  const msg = url.searchParams.get("msg") ?? "";
  if (path === "/shows" && request.method === "GET") return list(env, msg);
  if (path === "/shows/new" && request.method === "GET") return newShow(msg, url.searchParams.get("genre") ?? "");
  if (path === "/shows/new" && request.method === "POST") return createShow(request, env, who);
  const m = /^\/shows\/([a-z0-9-]+)$/.exec(path);
  if (m && request.method === "GET") return showPage(env, m[1], msg);
  const a = /^\/shows\/([a-z0-9-]+)\/ideas(?:\/(\d+)\/(start|dismiss))?$/.exec(path);
  if (a && request.method === "POST") return ideaAction(env, a[1], a[2] ? Number(a[2]) : 0, a[3] ?? "ask", who);
  return null;
}

async function list(env: Env, msg: string): Promise<Response> {
  const [shows, media] = await env.DB.batch([
    env.DB.prepare("SELECT * FROM shows ORDER BY updated_at DESC"),
    env.DB.prepare("SELECT show, data FROM show_media WHERE kind = 'character' GROUP BY show"),
  ]);
  const cover = new Map((media.results as any[]).map((r) => [r.show, r.data]));
  const rows = shows.results as unknown as ShowRow[];
  const folder = (g: string, label: string) => {
    const mine = rows.filter((s) => s.genre === g);
    const cards = mine.map((s) => `<a class="card showcard" href="/shows/${esc(s.slug)}">${cover.get(s.slug) ? `<img src="${esc(cover.get(s.slug))}" alt="">` : ""}
      <b>${esc(s.name)}</b><span class="chip ${s.status === "ready" ? "approved" : s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span></a>`).join("");
    return `<h2>${esc(label)}</h2><div class="shelfgrid">${cards}<a class="card showcard add" href="/shows/new?genre=${g}"><b>+ New ${esc(label.toLowerCase())} show</b></a></div>`;
  };
  const body = GENRES.map(([g, l]) => folder(g, l)).join("") +
    `<h2>Explainers</h2><div class="card">Raiyan's explainer channel lives on its own pages: <a href="/topics">topics</a> and <a href="/videos">videos</a>.</div>`;
  return page("Shows", "/shows", body, msg);
}

function newShow(msg: string, g: string): Response {
  const options = GENRES.map(([k, l]) => `<option value="${k}"${k === g ? " selected" : ""}>${l}</option>`).join("");
  return page("New show", "/shows", `<form method="post" action="/shows/new">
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
  try { f = await request.formData(); } catch { return redirect("/shows/new", "That did not send. Try again."); }
  const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
  const name = get("name", 80), premise = get("premise", 3000), genre = get("genre", 20), language = get("language", 10) === "english" ? "english" : "bangla";
  if (!name || !premise) return redirect("/shows/new", "A show needs a name and a basic story.");
  if (!GENRES.some(([k]) => k === genre)) return redirect("/shows/new", "Pick a genre.");
  let slug = slugify(name);
  for (let i = 2; await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?").bind(slug).first(); i++) slug = `${slugify(name)}-${i}`;
  const t = now();
  await env.DB.prepare(`INSERT INTO shows (slug, name, genre, language, premise, characters, look, status, detail, created_by, created_at, updated_at)
    VALUES (?,?,?,?,?,?,?,'queued','Waiting for the PC.',?,?,?)`).bind(slug, name, genre, language, premise, get("characters", 3000), get("look", 300), by(who), t, t).run();
  return redirect(`/shows/${slug}`, "Show created. The PC starts building it within a minute.");
}

async function showPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return page("Not found", "/shows", `<p><a href="/shows">Back to shows</a></p>`, msg, 404);
  const [media, eps, ideas, counts] = await env.DB.batch([
    env.DB.prepare("SELECT kind, name, data FROM show_media WHERE show = ? ORDER BY kind, name").bind(slug),
    env.DB.prepare("SELECT * FROM episodes WHERE series = ? ORDER BY created_at DESC LIMIT 50").bind(slug),
    env.DB.prepare("SELECT * FROM show_ideas WHERE show = ? AND status = 'new' ORDER BY id").bind(slug),
    env.DB.prepare("SELECT c.episode, COUNT(*) AS n FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? GROUP BY c.episode").bind(slug),
  ]);
  const commentCount = new Map((counts.results as any[]).map((r) => [r.episode, r.n]));
  const pics = (kind: string) => (media.results as any[]).filter((r) => r.kind === kind)
    .map((r) => `<figure class="${kind}"><img src="${esc(r.data)}" alt="${esc(r.name)}"><figcaption>${esc(r.name.replace(/_/g, " "))}</figcaption></figure>`).join("");
  const cast = pics("character"), places = pics("place");
  const episodes = (eps.results as unknown as EpisodeRow[]).map((e) => {
    const n = commentCount.get(e.id) ?? 0;
    return `<a class="card epcard" href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b>
    <span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>${steps(e.stage)}
    <small class="muted">${esc(e.detail)}</small><br><small>${n ? `${n} comment${n === 1 ? "" : "s"}` : "No comments yet"} · open to watch, comment, approve</small></a>`;
  }).join("");
  const ready = s.status === "ready";
  const base = `/shows/${esc(s.slug)}`;
  const ideaCards = (ideas.results as any[]).map((i) => `<div class="card idea"><b>${esc(i.title)}</b><p>${esc(i.pitch)}</p>${i.why ? `<small class="muted">${esc(i.why)}</small>` : ""}
    <div class="row"><form method="post" action="${base}/ideas/${i.id}/start"><button>Start this episode</button></form>
    <form method="post" action="${base}/ideas/${i.id}/dismiss"><button>Not this one</button></form></div></div>`).join("");
  const thinking = s.ideas_wanted ? `<p class="msg">Claude is thinking up the next episodes from the story so far and your comments. They appear here in a few minutes.</p>` : "";
  const ideasBlock = ready ? `<h2>Next episode ideas</h2>${thinking}${ideaCards || (thinking ? "" : `<p class="muted">No ideas waiting.</p>`)}
    <form method="post" action="${base}/ideas"><button>${ideaCards ? "Suggest different ideas" : "Suggest ideas"}</button></form>` : "";
  const start = ready ? `<h2>Your own idea</h2><form method="post" action="/new"><input type="hidden" name="kind" value="story"><input type="hidden" name="show" value="${esc(s.slug)}">
    <textarea name="brief" rows="3" required maxlength="2000" placeholder="What happens in this one?"></textarea><button class="big">Start episode</button></form>`
    : `<p class="msg">${esc(SHOW_WORDS[s.status] ?? s.status)}. ${esc(s.detail)}</p>`;
  return page(s.name, "/shows", `<p style="text-align:center"><span class="chip">${esc(genreLabel(s.genre))}</span><span class="chip">${esc(s.language)}</span>
    <span class="chip ${ready ? "approved" : s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span></p>
    <div class="card"><small class="muted">THE STORY</small><p>${esc(s.premise)}</p>${s.characters ? `<small class="muted">CHARACTER NOTES</small><p style="white-space:pre-wrap">${esc(s.characters)}</p>` : ""}</div>
    <h2>Episodes</h2>${episodes || `<p class="muted">None yet.</p>`}
    ${ideasBlock}${start}
    <h2>Cast</h2>${cast ? `<div class="gallery">${cast}</div>` : `<p class="muted">Pictures appear when the cast is painted.</p>`}
    ${places ? `<h2>Places</h2><div class="gallery wide">${places}</div>` : ""}`, msg);
}

async function ideaAction(env: Env, slug: string, id: number, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT status FROM shows WHERE slug = ?").bind(slug).first<{ status: string }>();
  if (!s) return redirect("/shows", "That show is not here.");
  const base = `/shows/${slug}`;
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
