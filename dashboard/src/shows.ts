// Shows: one folder per series, grouped by genre. Anyone signed in can start a new show from a name, a genre, a premise
// and a few lines about the characters; the engine builds it (Claude writes the bible and cast, the painter draws everyone)
// and sends back small preview pictures. Explainers are Raiyan's and stay on his pages.
import { Activity, activityOf, answer, commentText, did, isQuestion, noteStatement, panel, reached, SHOW_STEPS, talk, Where } from "./activity";
import { Env, now } from "./db";
import { ART, artOf, engineNote, EngineState, engineWords, EpisodeRow, pcStatus, runCard } from "./episodes";
import { quiet } from "./signal";
import { cloudFor, forRunner, requireRunner, runnerName, runnerOf, runnerWords } from "./runners";
import { queueEpisode } from "./studio";
import { by, count, esc, form, live, notFound, page, picture, redirect, thumb } from "./ui";

export const GENRES: [string, string][] = [["comedy", "Comedy"], ["horror", "Horror"], ["thriller", "Thriller"], ["psychological", "Psychological"], ["drama", "Drama"]];
const DEFAULT_SLOTS = JSON.stringify([{ days: "daily", time: "13:00", type: "short" }, { days: "daily", time: "21:00", type: "short" }, { days: "fri", time: "20:00", type: "video" }]);
const SHOW_STATUS = ["queued", "building", "painting", "ready", "failed"];
const SLUG = /^[a-z0-9][a-z0-9-]{1,60}$/;
const MEDIA_MAX = 400_000; // characters of a data: URL (about 300 kB of picture)

export interface ShowRow { run_by?: string; yt_channel?: string; kind?: string; youtube?: string; slots?: string; settings_dirty?: number; ideas_wanted?: number; ideas_at?: string; slug: string; name: string; genre: string; language: string; premise: string; characters: string; look: string; status: string; detail: string; created_by: string; created_at: string; updated_at: string }

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const genreLabel = (g: string) => GENRES.find(([k]) => k === g)?.[1] ?? g;
const SHOW_WORDS: Record<string, string> = { queued: "In line", building: "Writing the show", painting: "Painting the cast", ready: "Ready", failed: "Failed" };

/** Where a new show is on its road. */
export function showWhere(s: { status: string; detail: string; run_by?: string; updated_at: string }, pc?: EngineState): Where {
  const at = { queued: 0, building: 1, painting: 2, ready: 3 }[s.status] ?? 1;
  if (s.status === "failed") return { steps: SHOW_STEPS, at: /paint/i.test(s.detail) ? 2 : 1, mood: "stop", now: s.detail };
  const silent = pc && quiet(s, pc.signals);
  if (silent) return { steps: SHOW_STEPS, at, mood: "stop", now: silent.text };
  const waits = s.status === "queued" || /^Waiting for the free|trying again/.test(s.detail);
  return { steps: SHOW_STEPS, at, mood: s.status === "ready" ? "done" : waits ? "wait" : "go", now: s.status === "queued" ? s.run_by ? `In line for ${runnerName(s.run_by)}'s own keys.` : "In line. The cloud hasn't started on it yet." : s.detail || `${SHOW_WORDS[s.status]}.` };
}
const showStop = (a: Activity): number => ({ building: 1, painting: 2, ready: 3 } as Record<string, number>)[a.status] ?? 0;
const SHOW_SAID: Record<string, string> = { queued: "In line for the cloud.", building: "Writing the show's rules, cast and places.", painting: "The show is written. Painting the cast and places.", ready: "The show is ready for its first episode." };

export function slugify(name: string): string {
  return name.toLowerCase().normalize("NFKD").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 50) || "show";
}

// ---------- engine API ----------

export async function handleShowsApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/api\/shows(?:\/([^/]+))?(\/media|\/context|\/ideas)?$/.exec(url.pathname);
  if (!m) return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const slug = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !slug) {
    return json({ shows: forRunner((await env.DB.prepare("SELECT * FROM shows ORDER BY created_at").all()).results, me.runner) });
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
  if (me.runner && !(await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?1 AND (run_by = ?2 OR (?3 = '/ideas' AND ideas_by = ?2))").bind(slug, me.runner, m[2] ?? "").first())) return json({ error: "someone else's show" }, 403);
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
  if (old && old.status !== row.status) await noteStatement(env, `s:${slug}`, "step", SHOW_SAID[row.status] ?? `Something went wrong. ${row.detail}`, { author: cloudFor(me.runner), status: row.status, at: t }).run();
  if (!old) await env.DB.prepare("UPDATE shows SET slots = ? WHERE slug = ?").bind(DEFAULT_SLOTS, slug).run();
  if (wantIdeas) await env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = run_by WHERE slug = ?").bind(slug).run();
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
  const art = /^\/projects\/([a-z0-9-]+)\/art\/(character|place)\/([a-z0-9_-]{1,40})$/.exec(path);
  if (art && request.method === "GET") return picture((await env.DB.prepare("SELECT data FROM show_media WHERE show = ? AND kind = ? AND name = ?").bind(art[1], art[2], art[3]).first<{ data: string }>())?.data);
  const st = /^\/projects\/([a-z0-9-]+)\/settings$/.exec(path);
  if (st && request.method === "GET") return settingsPage(env, st[1], msg);
  if (st && request.method === "POST") return saveSettings(request, env, st[1]);
  if (path === "/projects/new" && request.method === "GET") return newShow(msg, url.searchParams.get("genre") ?? "");
  if (path === "/projects/new" && request.method === "POST") return createShow(request, env, who);
  const m = /^\/projects\/([a-z0-9-]+)$/.exec(path);
  if (m && request.method === "GET") return showPage(env, m[1], msg);
  const c = /^\/projects\/([a-z0-9-]+)\/comment$/.exec(path);
  if (c && request.method === "POST") return showComment(request, env, c[1], who);
  const a = /^\/projects\/([a-z0-9-]+)\/ideas(?:\/(\d+)\/(start|dismiss))?$/.exec(path);
  if (a && request.method === "POST") return ideaAction(env, a[1], a[2] ? Number(a[2]) : 0, a[3] ?? "ask", who);
  return null;
}

async function list(env: Env, msg: string): Promise<Response> {
  const [shows, eps] = await env.DB.batch([
    env.DB.prepare(`SELECT s.*, ${ART("s.slug")} AS art, (SELECT COUNT(*) FROM show_ideas i WHERE i.show = s.slug AND i.status = 'new') AS ideas FROM shows s ORDER BY updated_at DESC`),
    env.DB.prepare("SELECT series, COUNT(*) AS n, SUM(status = 'awaiting_approval') AS waiting FROM episodes GROUP BY series"),
  ]);
  const counts = new Map((eps.results as any[]).map((r) => [r.series, r]));
  const rows = shows.results as unknown as (ShowRow & { art: string; ideas: number })[];
  const card = (s: ShowRow & { art: string; ideas: number }) => {
    const c: any = counts.get(s.slug), href = `/projects/${esc(s.slug)}`;
    const line = s.kind === "explainers" ? "One topic a video, researched and sourced" : [c ? count(c.n, "episode") : "No episodes yet", s.ideas ? count(s.ideas, "new idea") : ""].filter(Boolean).join(" · ");
    return `<div class="card vid">${thumb(href, artOf(s.slug, s.art), `Open ${s.name}`)}<div class="in"><h3><a href="${href}">${esc(s.name)}</a></h3>
      <small>${esc(s.kind === "explainers" ? "Explainers" : genreLabel(s.genre))} · ${esc(line)}</small>
      ${c?.waiting ? `<p><span class="chip awaiting_approval">${c.waiting} to approve</span></p>` : ""}${s.status === "ready" ? "" : `<p><span class="chip ${s.status === "failed" ? "failed" : "running"}">${esc(SHOW_WORDS[s.status] ?? s.status)}</span></p>`}</div></div>`;
  };
  const series = rows.filter((s) => (s.kind ?? "series") === "series");
  const others = rows.filter((s) => s.kind === "explainers");
  return page("Shows", "/projects", `<p class="lead">Each show has its own cast, look, YouTube channel and posting times.</p>
    <a class="btn main" href="/projects/new">New show</a>
    <h2>Story shows</h2>${series.length ? `<div class="grid">${series.map(card).join("")}</div>` : `<p class="muted">None yet. Give a name and a basic story, and the cloud writes the cast and paints them.</p>`}
    <h2>Explainers</h2><div class="grid">${others.map(card).join("")}</div>`, { msg });
}

function newShow(msg: string, g: string): Response {
  const options = GENRES.map(([k, l]) => `<option value="${k}"${k === g ? " selected" : ""}>${l}</option>`).join("");
  return page("New show", "/projects", `<p class="lead">The cloud writes the show's rules and cast, then paints every character. Their pictures appear on the show's page for you to check.</p><form method="post" action="/projects/new">
    <label>Name<input type="text" name="name" required maxlength="80" placeholder="e.g. Night Guard"></label>
    <label>Genre<select name="genre">${options}</select></label>
    <label>Language<select name="language"><option value="bangla">Bangla</option><option value="english">English</option></select></label>
    <label>The basic story<textarea name="premise" required maxlength="3000" rows="4" placeholder="A night guard at an old Tejgaon factory starts hearing the machines run after midnight."></textarea></label>
    <label>Characters, a line each (optional: the writers invent the rest)<textarea name="characters" maxlength="3000" rows="4" placeholder="Rafi, 30s, the guard, nervous, sends money home&#10;Mina, his sister, nurse, does not believe in ghosts"></textarea></label>
    <label>Look (optional)<input type="text" name="look" maxlength="300" placeholder="Leave empty for the genre's look"></label>
    <button class="big">Create the show</button></form>`, { msg, back: ["/projects", "Shows"] });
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
    VALUES (?,?,?,?,?,?,?,'queued','Waiting for the cloud to start.',?,?,?)`).bind(slug, name, genre, language, premise, get("characters", 3000), get("look", 300), by(who), t, t).run();
  await env.DB.prepare("UPDATE shows SET slots = ?, run_by = ? WHERE slug = ?").bind(DEFAULT_SLOTS, runnerOf(who), slug).run();
  await did(env, `s:${slug}`, who, "Show created. It's in line for the cloud.", { status: "queued", at: t }).run();
  return redirect(`/projects/${slug}`, `Show created. ${await engineNote(env, who)}`);
}

async function showPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return notFound("/projects", "See all shows");
  if (s.kind === "explainers") return explainersPage(env, s, msg);
  const [media, eps, ideas, counts] = await env.DB.batch([
    env.DB.prepare("SELECT kind, name FROM show_media WHERE show = ? ORDER BY kind, name").bind(slug),
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE series = ? ORDER BY created_at DESC LIMIT 50`).bind(slug),
    env.DB.prepare("SELECT * FROM show_ideas WHERE show = ? AND status = 'new' ORDER BY id").bind(slug),
    env.DB.prepare("SELECT c.episode, COUNT(*) AS n FROM episode_comments c JOIN episodes e ON e.id = c.episode WHERE e.series = ? GROUP BY c.episode").bind(slug),
  ]);
  const commentCount = new Map((counts.results as any[]).map((r) => [r.episode, r.n]));
  const base = `/projects/${esc(s.slug)}`;
  const pics = (kind: string) => (media.results as any[]).filter((r) => r.kind === kind)
    .map((r) => `<figure><img src="${base}/art/${kind}/${esc(r.name)}" alt="${esc(r.name)}" loading="lazy"><figcaption>${esc(r.name.replace(/_/g, " "))}</figcaption></figure>`).join("");
  const cast = pics("character"), places = pics("place");
  const [pc, said] = await Promise.all([pcStatus(env), activityOf(env, `s:${slug}`)]), theirs = await runnerWords(env, s.run_by ?? "");
  const episodes = (eps.results as unknown as EpisodeRow[]).map((e) => {
    const n = commentCount.get(e.id) ?? 0;
    return runCard(e, pc, n ? `<p><small><a href="/episodes/${encodeURIComponent(e.id)}#comments">${count(n, "comment")}</a></small></p>` : "");
  }).join("");
  const ready = s.status === "ready";
  const ideaCards = (ideas.results as any[]).map((i) => `<div class="card"><h3>${esc(i.title)}</h3><p>${esc(i.pitch)}</p>${i.why ? `<small>${esc(i.why)}</small>` : ""}
    <div class="row">${form(`${base}/ideas/${i.id}/start`, "Start this episode", "main")}${form(`${base}/ideas/${i.id}/dismiss`, "Not this one", "quiet")}</div></div>`).join("");
  const thinking = s.ideas_wanted ? `<p class="msg">New ideas are on their way, based on the story so far and your comments. They come with the cloud's next run.</p>` : "";
  const make = ready ? `<h2 id="make">Next episode</h2><form method="post" action="/new" class="card"><input type="hidden" name="kind" value="story"><input type="hidden" name="show" value="${esc(s.slug)}">
    <label style="margin-top:0">Your own idea<textarea name="brief" rows="3" required maxlength="2000" placeholder="What happens in this one? A sentence or two is enough."></textarea></label><button class="big">Start episode</button></form>
    ${thinking}${ideaCards ? `<h3 style="margin:22px 0 10px">Or pick an idea</h3><div class="grid">${ideaCards}</div>` : ""}${s.ideas_wanted ? "" : form(`${base}/ideas`, ideaCards ? "Suggest different ideas" : "Suggest ideas")}`
    : live("where", panel(showWhere(s, pc), reached(said, s.created_at, showStop), s.status === "failed" ? "" : theirs ? `<p>${esc(theirs)} <a href="/team">Team</a></p>` : `<p><span class="live ${engineWords(pc).dot}"></span>${esc(engineWords(pc).text)}</p>${pc.button && !pc.online ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}`));
  const conversation = !ready || said.length ? talk(said, `${base}/comment`, { hint: "Notes stay with the show for everyone who signs in. Before the writers start, they are added to its story too." }) : "";
  const cover = (media.results as any[]).find((r) => r.kind === "place");
  return page(s.name, "/projects", `${cover ? `<div class="thumb" style="border-radius:20px;max-height:300px;width:100%"><img src="${base}/art/place/${esc(cover.name)}" alt=""></div>` : ""}
    <h1 style="margin-top:16px">${esc(s.name)}</h1><p><span class="chip">${esc(genreLabel(s.genre))}</span> <span class="chip">${esc(s.language.replace(/^./, (c) => c.toUpperCase()))}</span></p>
    <p class="lead">${esc(s.premise)}</p>
    ${make}
    ${ready ? "" : conversation}
    <h2>Episodes</h2>${live("episodes", episodes ? `<div class="grid">${episodes}</div>` : `<p class="muted">None yet. Start the first one above.</p>`)}
    <h2>Cast</h2>${live("cast", cast ? `<div class="gallery">${cast}</div>` : `<p class="muted">Pictures appear when the cast is painted.</p>`)}${s.characters ? `<details><summary>Character notes</summary><p class="pre">${esc(s.characters)}</p></details>` : ""}
    ${places ? `<h2>Places</h2><div class="gallery wide">${places}</div>` : ""}
    ${ready ? conversation : ""}
    <h2>Posting</h2>${projectStrip(s)}`, { msg, heading: false, poll: !ready && s.status !== "failed" ? 8 : (eps.results as any[]).some((e) => ["queued", "running", "waiting"].includes(e.status)) ? 10 : undefined, back: ["/projects", "Shows"] });
}

async function showComment(request: Request, env: Env, slug: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return redirect("/projects", "That show is not here.");
  const text = await commentText(request), author = by(who), t = now();
  if (!text) return redirect(`/projects/${slug}`, "Write something first.");
  let kept = "Noted, for everyone who signs in.";
  if (s.status === "queued" && !isQuestion(text)) {
    const r = await env.DB.prepare("UPDATE shows SET premise = substr(premise || ?, 1, 4000) WHERE slug = ? AND status = 'queued'").bind(`\n\nAlso, from ${author}: ${text}`, slug).run();
    if (r.meta.changes) kept = "Added to the show's story, so the writers will see it.";
  }
  const w = showWhere(s, await pcStatus(env)), status = s.status === "ready" ? "The show is ready. You can start an episode at the top of this page." : s.status === "queued" ? `The show is in line and hasn't been started. ${await runnerWords(env, s.run_by ?? "") ?? engineWords(await pcStatus(env)).text}`
    : s.status === "failed" ? `Setting up the show failed. ${s.detail}` : `The show is on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}`;
  await env.DB.batch([noteStatement(env, `s:${slug}`, "comment", text, { author, at: t }), noteStatement(env, `s:${slug}`, "reply", answer(status, text, kept), { at: new Date(Date.parse(t) + 1).toISOString() })]);
  return redirect(`/projects/${slug}`, "Comment added.", "#comments");
}

async function ideaAction(env: Env, slug: string, id: number, action: string, who: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT status FROM shows WHERE slug = ?").bind(slug).first<{ status: string }>();
  if (!s) return redirect("/projects", "That show is not here.");
  const base = `/projects/${slug}`;
  if (action === "ask") {
    await env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = ? WHERE slug = ?").bind(runnerOf(who), slug).run();
    await did(env, `s:${slug}`, who, "Asked for new episode ideas.").run();
    return redirect(base, `Asked for new ideas. ${await engineNote(env, who)}`);
  }
  const idea = await env.DB.prepare("SELECT * FROM show_ideas WHERE id = ? AND show = ? AND status = 'new'").bind(id, slug).first<any>();
  if (!idea) return redirect(base, "That idea is gone.");
  if (action === "dismiss") {
    await env.DB.prepare("UPDATE show_ideas SET status = 'dismissed' WHERE id = ?").bind(id).run();
    await did(env, `s:${slug}`, who, `Set aside the idea "${idea.title}".`).run();
    return redirect(base, "Idea set aside.");
  }
  if (s.status !== "ready") return redirect(base, "The show is not ready yet.");
  const epId = await queueEpisode(env, slug, `${idea.title}\n${idea.pitch}`, who);
  await env.DB.prepare("UPDATE show_ideas SET status = 'used' WHERE id = ?").bind(id).run();
  return redirect(`/episodes/${epId}`, `Episode added. ${await engineNote(env, who)}`);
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
  const slots = parseSlots(s.slots), series = (s.kind ?? "series") === "series";
  return `<div class="card"><p style="margin-top:0"><small>YouTube channel</small><br>${s.yt_channel ? `<b>${esc(s.yt_channel)} ✓</b>` : `${s.youtube ? `<b>${esc(s.youtube)}</b>, ` : ""}not connected yet`}${series ? ` · <a href="/channels">${s.yt_channel ? "Change" : "Connect"}</a>` : ""}</p>
    <p><small>Posting times, Dhaka</small><br>${!series ? "Explainers are uploaded by hand after you approve them." : slots.length ? slots.map((x) => esc(slotWords(x))).join("<br>") : "None set, so nothing is scheduled"}</p>
    <a class="btn" href="/projects/${esc(s.slug)}/settings">Change settings</a></div>`;
}

async function explainersPage(env: Env, s: ShowRow, msg: string): Promise<Response> {
  const [topics, videos] = await env.DB.batch([
    env.DB.prepare("SELECT COUNT(*) AS n, SUM(status = 'approved') AS lined FROM topics WHERE status IN ('proposed','approved')"),
    env.DB.prepare("SELECT COUNT(*) AS n, SUM(status IN ('awaiting_approval','needs_attention')) AS waiting, SUM(status = 'published') AS live FROM videos"),
  ]);
  const t = topics.results[0] as any, v = videos.results[0] as any;
  return page(s.name, "/projects", `<p class="lead">Research, script, pictures and voice, with a source for every claim.</p>
    <div class="card facts"><div><small>Videos made</small><br><b>${v.n}</b></div><div><small>To review</small><br><b>${v.waiting ?? 0}</b></div><div><small>Published</small><br><b>${v.live ?? 0}</b></div><div><small>Topics lined up</small><br><b>${t.lined ?? 0}</b></div></div>
    <div class="row"><a class="btn main" href="/new?kind=explainer">New explainer</a><a class="btn" href="/videos">Videos</a><a class="btn" href="/topics">Topics</a><a class="btn" href="/comments">YouTube replies</a><a class="btn" href="/settings">Explainer settings</a></div>
    <h2>Posting</h2>${projectStrip(s)}`, { msg, back: ["/projects", "Shows"] });
}

async function settingsPage(env: Env, slug: string, msg: string): Promise<Response> {
  const s = await env.DB.prepare("SELECT * FROM shows WHERE slug = ?").bind(slug).first<ShowRow>();
  if (!s) return notFound("/projects", "See all shows");
  const slots = parseSlots(s.slots);
  const sel = (name: string, opts: [string, string][], v: string, blank = false) =>
    `<select name="${name}">${blank ? `<option value="">(none)</option>` : ""}${opts.map(([k, l]) => `<option value="${k}"${k === v ? " selected" : ""}>${l}</option>`).join("")}</select>`;
  const rows = Array.from({ length: SLOT_ROWS }, (_, i) => {
    const x = slots[i];
    return `<div class="slot">${sel(`days${i}`, DAYS, x?.days ?? "", true)}<input type="time" aria-label="Time" name="time${i}" value="${esc(x?.time ?? "")}">${sel(`type${i}`, TYPES, x?.type ?? "short")}</div>`;
  }).join("");
  const series = (s.kind ?? "series") === "series";
  return page(`${s.name}: settings`, "/projects", `<form method="post" action="/projects/${esc(s.slug)}/settings">
    <label>Name<input type="text" name="name" required maxlength="80" value="${esc(s.name)}"></label>
    ${series ? `<label>Look (every new picture is painted in this style)<textarea name="look" rows="3" maxlength="300">${esc(s.look)}</textarea></label>
    <label>Language<select name="language"><option value="bangla"${s.language === "bangla" ? " selected" : ""}>Bangla</option><option value="english"${s.language === "english" ? " selected" : ""}>English</option></select></label>` : ""}
    <label>YouTube channel <small>its name or @handle, for your own reference</small><input type="text" name="youtube" maxlength="100" value="${esc(s.youtube ?? "")}" placeholder="@yourchannel"></label>
    ${series ? `<h2>Posting times (Dhaka)</h2><p class="muted">Approved videos fill these slots in order. Choose (none) to remove one.</p>${rows}` : `<p class="muted">Explainers are uploaded by hand, so they have no posting times.</p>`}
    <button class="big">Save</button></form>`, { msg, back: [`/projects/${s.slug}`, s.name] });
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
  const kept = series ? JSON.stringify(slots) : (s.slots ?? "[]"); // an explainer project shows no posting rows
  const half = Array.from({ length: SLOT_ROWS }, (_, i) => i).filter((i) => !!get(`days${i}`, 10) !== !!get(`time${i}`, 5)).map((i) => i + 1);
  const note = half.length ? ` Posting row ${half.join(" and ")} was left out: it needs both a day and a time.` : "";
  const dirty = series && (name !== s.name || look !== s.look || language !== s.language) ? 1 : (s.settings_dirty ?? 0);
  await env.DB.prepare("UPDATE shows SET name = ?, look = ?, language = ?, youtube = ?, slots = ?, settings_dirty = ?, updated_at = ? WHERE slug = ?")
    .bind(name, look, language, get("youtube", 100), kept, dirty, now(), slug).run();
  return redirect(`/projects/${slug}`, `${dirty && series ? "Saved. The cloud updates the show at its next run, and new pictures use the new look." : "Saved."}${note}`);
}
