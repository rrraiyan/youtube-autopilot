// The task-first front of the dashboard: New (start a sitcom story or an explainer in one step),
// Needs you (everything waiting on a person, both shows, with the buttons right there), and
// Library (everything made). Explainer data and actions are Raiyan's, reused as they are.
import { Env, decide, getSettings, now } from "./db";
import { budgetHtml, EpisodeRow, pcBanner, pcStatus, runCard, STATUS_WORDS, steps } from "./episodes";
import { dispatch } from "./github";
import { attentionCards, esc } from "./pages";
import { todayPosts, when } from "./posts";
import { CSP, FOOT, libraryTabs, masthead, THEME_CSS } from "./theme";

const page = (title: string, path: string, body: string, msg = "", status = 200) =>
  new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${THEME_CSS}</style></head><body>
${masthead(path)}${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${body}${FOOT}</body></html>`,
  { status, headers: { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" } });

const redirect = (path: string, msg = "") =>
  new Response(null, { status: 303, headers: { location: msg ? `${path}${path.includes("?") ? "&" : "?"}msg=${encodeURIComponent(msg)}` : path, "cache-control": "no-store" } });

const btn = (action: string, label: string) => `<form method="post" action="${esc(action)}"><button>${esc(label)}</button></form>`;
const by = (who: string) => (who.startsWith("invite:") ? who.slice(7) : "owner");

export async function handleStudio(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  if (url.pathname === "/" && request.method === "GET") return needsYou(env, msg);
  if (url.pathname === "/library" && request.method === "GET") return library(env, msg);
  if (url.pathname === "/new" && request.method === "GET") return newPage(env, msg, url.searchParams.get("kind") ?? "story", url.searchParams.get("show") ?? "");
  if (url.pathname === "/new" && request.method === "POST") return start(request, env, who);
  return null;
}

/** A new episode of a show, queued for the PC's writers' room. Returns its id. */
export async function queueEpisode(env: Env, show: string, brief: string, author: string): Promise<string> {
  const d = new Date();
  const stamp = d.toISOString().slice(2, 19).replace(/[-:T]/g, "").replace(/^(\d{6})(\d{6})$/, "$1-$2");
  const id = `s${stamp}-${crypto.getRandomValues(new Uint8Array(2)).reduce((a, b) => a + b.toString(16).padStart(2, "0"), "")}`;
  const t = now();
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO episodes (id, series, title, stage, status, detail, brief, created_by, created_at, updated_at)
       VALUES (?, ?, ?, 'script', 'queued', 'Waiting for the writers'' room on the PC.', ?, ?, ?, ?)`)
      .bind(id, show, brief.split("\n")[0].slice(0, 80), brief, author, t, t),
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, 'note', '', 'queued', ?, ?)")
      .bind(id, `started by ${author}`, t),
  ]);
  return id;
}

// ---------- New ----------

async function newPage(env: Env, msg: string, kind: string, show: string): Promise<Response> {
  const shows = (await env.DB.prepare("SELECT slug, name, genre FROM shows WHERE status = 'ready' AND kind = 'series' ORDER BY genre, name").all<any>()).results;
  const opt = (k: string, title: string, line: string) =>
    `<label><input type="radio" name="kind" value="${k}"${kind === k ? " checked" : ""}><div class="card"><b>${title}</b>${line}</div></label>`;
  const choices = shows.map((x) => `<option value="${esc(x.slug)}"${x.slug === show ? " selected" : ""}>${esc(x.name)} (${esc(x.genre)})</option>`).join("")
    || `<option value="bangla-comedy">Bangla comedy</option>`;
  return page("Start something", "/new", `<form method="post" action="/new">
    <div class="choose">${opt("story", "Episode", "A new episode of one of your shows: written, judged, checked, voiced and animated.")}
    ${opt("explainer", "Explainer", "A topic for Raiyan's explainer engine: research, script, pictures, video.")}</div>
    <label>Show (for an episode)<select name="show">${choices}</select></label>
    <label>The idea, in a few words or a few lines<textarea name="brief" rows="5" required maxlength="2000" placeholder="Episode: Abbu fights the landlord over the water bill, Samira films it for TikTok.&#10;Explainer: first line is the topic, anything below is a note."></textarea></label>
    <button class="big">Start</button></form>
    <p class="muted" style="text-align:center">Want a whole new series? <a href="/projects/new">Create one</a> (comedy, horror, thriller, psychological, drama).</p>`, msg);
}

async function start(request: Request, env: Env, who: string): Promise<Response> {
  let f: FormData;
  try {
    f = await request.formData();
  } catch {
    return redirect("/new", "That did not send. Try again.");
  }
  const kind = String(f.get("kind") ?? "");
  const brief = String(f.get("brief") ?? "").trim().slice(0, 2000);
  if (!brief) return redirect(`/new?kind=${encodeURIComponent(kind)}`, "Write the idea first.");
  if (kind === "sitcom" || kind === "story") {
    const show = String(f.get("show") ?? "bangla-comedy");
    const known = show === "bangla-comedy" || (await env.DB.prepare("SELECT 1 FROM shows WHERE slug = ? AND status = 'ready' AND kind = 'series'").bind(show).first());
    if (!known) return redirect("/new", "That show is not ready yet.");
    const id = await queueEpisode(env, show, brief, by(who));
    return redirect(`/episodes/${id}`, "Started. The writers' room picks it up within a minute.");
  }
  if (kind === "explainer") {
    const [first, ...rest] = brief.split("\n");
    const title = first.trim().slice(0, 200);
    const settings = await getSettings(env);
    const res = await env.DB.prepare(
      `INSERT OR IGNORE INTO topics (profile, title, source, detail, status, priority, created_at)
       VALUES (?, ?, 'manual', ?, 'approved', (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics), ?)`,
    ).bind(settings.active_profile, title, rest.join("\n").trim(), now()).run();
    if (!res.meta.changes) return redirect("/new?kind=explainer", "That explainer topic already exists.");
    const id = Number(res.meta.last_row_id);
    await decide(env, "topic", String(id), "approve", "", title, `started from New by ${by(who)}`);
    const result = await dispatch(env, settings.github_ref, id);
    return redirect("/", result.ok ? "Explainer started." : `Explainer queued first in line. ${result.message}`);
  }
  return redirect("/new", "Pick Episode or Explainer.");
}

// ---------- Needs you ----------

const episodeCard = (e: EpisodeRow, actions: string) => `<div class="card"><a href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b></a>
  <span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span><br><small class="muted">${esc(e.series || "episode")} · ${esc(e.detail)}</small>${actions}</div>`;

async function needsYou(env: Env, msg: string): Promise<Response> {
  const [mine, running, making, ideas] = await env.DB.batch([
    env.DB.prepare("SELECT e.*, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE status IN ('awaiting_approval','stopped','failed') OR (status IN ('approved','rejected') AND EXISTS (SELECT 1 FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval')) ORDER BY CASE status WHEN 'awaiting_approval' THEN 0 ELSE 1 END, updated_at DESC"),
    env.DB.prepare("SELECT * FROM episodes WHERE status IN ('queued','running','waiting') ORDER BY updated_at DESC"),
    env.DB.prepare("SELECT t.title, v.id AS video, v.updated_at, CASE WHEN json_valid(v.metadata) THEN json_extract(v.metadata, '$.progress') END AS progress FROM topics t LEFT JOIN videos v ON v.id = (SELECT MAX(id) FROM videos WHERE topic_id = t.id AND status = 'making') WHERE t.status = 'making' ORDER BY t.id DESC"),
    env.DB.prepare("SELECT s.slug, s.name, COUNT(i.id) AS n FROM shows s JOIN show_ideas i ON i.show = s.slug AND i.status = 'new' GROUP BY s.slug"),
  ]);
  const pc = await pcStatus(env);
  const waiting = (mine.results as unknown as EpisodeRow[]);
  const approve = waiting.filter((e) => !["stopped", "failed"].includes(e.status)).map((e) => runCard(e, pc.online)).join("");
  const stuck = waiting.filter((e) => ["stopped", "failed"].includes(e.status)).map((e) => runCard(e, pc.online)).join("");
  const explainer = await attentionCards(env);
  const quiet = explainer.includes("Nothing needs you right now.");
  const ideaLine = (ideas.results as any[]).map((r) => `<a class="pill" href="/projects/${esc(r.slug)}">${esc(r.name)}: ${r.n} new idea${r.n === 1 ? "" : "s"}</a>`).join("");
  const progress = (running.results as unknown as EpisodeRow[]).map((e) => runCard(e, pc.online)).join("")
    + (making.results as any[]).map((t) => `<div class="card">${t.video ? `<a href="/videos/${t.video}"><b>${esc(t.title)}</b></a>` : `<b>${esc(t.title)}</b>`} <span class="chip running">Explainer being made</span>${t.progress ? `<br><small class="muted">${esc(t.progress)} · since ${esc(when(t.updated_at))}</small>` : ""}</div>`).join("");
  const section = (title: string, body: string, empty: string) => `<h2>${title}</h2>${body || `<p class="muted center">${empty}</p>`}`;
  return page("Today", "/", pcBanner(pc)
    + section("To approve", approve, "Nothing waiting for approval.")
    + section("Stuck", stuck, "Nothing stuck.")
    + (quiet ? "" : `<h2>Explainers</h2>${explainer}`)
    + section("Running now", progress, `Nothing running. <a href="/new">Start something</a>.`)
    + (ideaLine ? `<h2>Ideas ready</h2><p class="center">${ideaLine}</p>` : "")
    + section("Posting today", await todayPosts(env), `Nothing goes out today. <a href="/calendar">See the calendar</a>.`)
    + await budgetHtml(env), msg);
}

// ---------- Library ----------

async function library(env: Env, msg: string): Promise<Response> {
  const [eps, vids] = await env.DB.batch([
    env.DB.prepare("SELECT id, title, status, stage, series, updated_at FROM episodes ORDER BY updated_at DESC LIMIT 100"),
    env.DB.prepare("SELECT id, slug, status, metadata, updated_at FROM videos ORDER BY id DESC LIMIT 100"),
  ]);
  const items = [
    ...(eps.results as any[]).map((e) => ({ at: String(e.updated_at), html: `<a href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b></a> <small class="muted">${esc(e.series || "Episode")}</small> <span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>` })),
    ...(vids.results as any[]).map((v) => {
      let title = v.slug || `Video ${v.id}`;
      try { title = JSON.parse(v.metadata).title || title; } catch { /* keep slug */ }
      return { at: String(v.updated_at), html: `<a href="/videos/${v.id}"><b>${esc(title)}</b></a> <small class="muted">Explainer</small> <span class="chip ${esc(v.status)}">${esc(String(v.status).replace(/_/g, " "))}</span>` };
    }),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return page("Library", "/library", libraryTabs("/library") + (items.map((i) => `<div class="card">${i.html}</div>`).join("") || `<p class="muted">Nothing made yet.</p>`), msg);
}
