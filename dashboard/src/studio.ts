// The front of the dashboard: Home (what needs you, what is being made, what goes out next), Create (start an episode or
// an explainer in one step) and Library (everything made). Explainer data and actions are Raiyan's, reused as they are.
import { Activity, did, roadCard } from "./activity";
import { Env, decide, getSettings, now } from "./db";
import { ART, artOf, budgetHtml, engineNote, EpisodeRow, engineWords, pcStatus, runCard, STATUS_WORDS } from "./episodes";
import { dispatch, startShowsEngine } from "./github";
import { attention, JOBS, VIDEO_WORDS, whereTopic } from "./pages";
import { comingPosts, when } from "./posts";
import { runnerOf } from "./runners";
import { showWhere } from "./shows";
import { ASKED, quiet, quietExplainer } from "./signal";
import { icon } from "./theme";
import { by, count, esc, form, live, page, redirect, thumb } from "./ui";

export async function handleStudio(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const msg = url.searchParams.get("msg") ?? "";
  if (url.pathname === "/" && request.method === "GET") return home(env, msg);
  if (url.pathname === "/activity" && request.method === "GET") return activityPage(env, url.searchParams.get("line") ?? "", Number(url.searchParams.get("page")));
  if (url.pathname === "/library" && request.method === "GET") return library(env, msg);
  if (url.pathname === "/new" && request.method === "GET") return newPage(env, msg, url.searchParams.get("kind") ?? "story", url.searchParams.get("show") ?? "");
  if (url.pathname === "/new" && request.method === "POST") return start(request, env, who);
  if (url.pathname === "/engine/start" && request.method === "POST") {
    await did(env, "c:", who, "Asked the cloud to start now.").run();
    return redirect("/", (await startShowsEngine(env))?.message ?? "The cloud can't be started from here yet. It checks for new work by itself every few hours.");
  }
  return null;
}

/** A new episode of a show, queued for the writers' room. Returns its id. */
export async function queueEpisode(env: Env, show: string, brief: string, who: string): Promise<string> {
  const author = by(who);
  const d = new Date();
  const stamp = d.toISOString().slice(2, 19).replace(/[-:T]/g, "").replace(/^(\d{6})(\d{6})$/, "$1-$2");
  const id = `s${stamp}-${crypto.getRandomValues(new Uint8Array(2)).reduce((a, b) => a + b.toString(16).padStart(2, "0"), "")}`;
  const t = now();
  await env.DB.batch([
    env.DB.prepare(`INSERT INTO episodes (id, series, title, stage, status, detail, brief, created_by, run_by, created_at, updated_at)
       VALUES (?, ?, ?, 'script', 'queued', 'Waiting for the writers'' room.', ?, ?, ?, ?, ?)`)
      .bind(id, show, brief.split("\n")[0].slice(0, 80), brief, author, runnerOf(who), t, t),
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, 'note', '', 'queued', ?, ?)")
      .bind(id, `started by ${author}`, t),
    did(env, `e:${id}`, who, "Episode started. It's in line for the cloud.", { stage: "script", status: "queued", at: t }),
  ]);
  return id;
}

// ---------- Create ----------

const explainersOf = (env: Env) => env.DB.prepare(`SELECT t.id, t.title, t.status, v.id AS video, v.updated_at, CASE WHEN json_valid(v.metadata) THEN json_extract(v.metadata, '$.progress') END AS progress, ${ASKED} AS asked FROM topics t LEFT JOIN videos v ON v.id = (SELECT MAX(id) FROM videos WHERE topic_id = t.id AND status = 'making') WHERE t.status = 'making' OR (t.status = 'approved' AND t.priority > 0) ORDER BY t.status = 'making' DESC, t.priority DESC LIMIT 6`);
const ideasOf = (env: Env) => env.DB.prepare("SELECT i.id, i.show, i.title, i.pitch, s.name FROM show_ideas i JOIN shows s ON s.slug = i.show WHERE i.status = 'new' AND s.status = 'ready' ORDER BY i.id DESC LIMIT 6");
const ideaCards = (rows: any[]) => `<div class="grid">${rows.map((i) => `<div class="card"><h3>${esc(i.title)}</h3><small>${esc(i.name)}</small><p>${esc(i.pitch)}</p>
  <div class="row">${form(`/projects/${i.show}/ideas/${i.id}/start`, "Make this one", "main")}${form(`/projects/${i.show}/ideas/${i.id}/dismiss`, "Not this one", "quiet")}</div></div>`).join("")}</div>`;

async function newPage(env: Env, msg: string, kind: string, show: string): Promise<Response> {
  const [found, ideas] = await env.DB.batch([
    env.DB.prepare(`SELECT s.slug, s.name, s.genre, ${ART("s.slug")} AS art FROM shows s WHERE s.status = 'ready' AND s.kind = 'series' ORDER BY s.updated_at DESC`),
    ideasOf(env),
  ]);
  const shows = found.results as any[];
  if (!shows.length) shows.push({ slug: "bangla-comedy", name: "Bangla comedy", genre: "comedy", art: "" });
  const picked = shows.some((x) => x.slug === show) ? show : shows[0].slug;
  const opt = (k: string, title: string, line: string) => `<label><input type="radio" name="kind" value="${k}"${(kind === "explainer") === (k === "explainer") ? " checked" : ""}><div class="opt"><div class="tx"><b>${title}</b>${line}</div></div></label>`;
  const choices = shows.map((x) => `<label><input type="radio" name="show" value="${esc(x.slug)}"${x.slug === picked ? " checked" : ""}><div class="opt"><div class="thumb">${x.art ? `<img src="${esc(artOf(x.slug, x.art))}" alt="">` : icon("shows")}</div><div class="tx"><b>${esc(x.name)}</b></div></div></label>`).join("");
  return page("Create", "/new", `<p class="lead">Give the idea. The cloud writes it, voices it and draws it, then you watch it here before anything is posted.</p>
    <form method="post" action="/new">
    <div class="pick">${opt("story", "Episode", "A new story for one of your shows")}${opt("explainer", "Explainer", "One topic, researched and explained")}</div>
    <div class="foryarn"><h2>Which show?</h2><div class="pick three">${choices}</div><a class="btn" href="/projects/new">New show</a></div>
    <label><span class="foryarn">What happens in it?</span><span class="forfact">What should it explain? <small>Topic on the first line, any notes below.</small></span>
    <textarea name="brief" rows="5" required maxlength="2000" placeholder="A sentence or two is enough"></textarea></label>
    <button class="big"><span class="foryarn">Start episode</span><span class="forfact">Start explainer</span></button></form>
    ${ideas.results.length ? `<h2>Or pick an episode idea</h2>${ideaCards(ideas.results as any[])}` : ""}`, { msg });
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
    const id = await queueEpisode(env, show, brief, who);
    return redirect(`/episodes/${id}`, `Episode added. ${await engineNote(env, who)}`);
  }
  if (kind === "explainer") {
    const [first, ...rest] = brief.split("\n");
    const title = first.trim().slice(0, 200);
    const settings = await getSettings(env);
    const res = await env.DB.prepare(
      `INSERT OR IGNORE INTO topics (profile, title, source, detail, status, priority, created_at)
       VALUES (?, ?, 'manual', ?, 'approved', (SELECT COALESCE(MAX(priority), 0) + 1 FROM topics), ?)`,
    ).bind(settings.active_profile, title, rest.join("\n").trim(), now()).run();
    if (!res.meta.changes) {
      const there = await env.DB.prepare("SELECT id FROM topics WHERE profile = ? AND title = ? COLLATE NOCASE").bind(settings.active_profile, title).first<{ id: number }>();
      return redirect(`/topics/${there?.id}`, "You already have this one. Here is how it stands.");
    }
    const id = Number(res.meta.last_row_id);
    await decide(env, "topic", String(id), "approve", "", title, `started from New by ${by(who)}`);
    const result = await dispatch(env, settings.github_ref, id, who);
    await did(env, `t:${id}`, who, result.ok ? "Explainer started." : `Explainer saved, first in line. ${result.message}`).run();
    return redirect(`/topics/${id}`, result.ok ? "Explainer started." : `Explainer saved, first in line. ${result.message}`);
  }
  return redirect("/new", "Pick Episode or Explainer.");
}

// ---------- Home ----------

async function home(env: Env, msg: string): Promise<Response> {
  const since = new Date(Date.now() - 30 * 86_400_000).toISOString();
  const [mine, running, making, ideas, building, tally] = await env.DB.batch([
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name, (SELECT COUNT(*) FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval') AS shorts_waiting FROM episodes e WHERE status IN ('awaiting_approval','stopped','failed') OR (status IN ('approved','rejected') AND EXISTS (SELECT 1 FROM shorts s WHERE s.episode = e.id AND s.status = 'awaiting_approval')) ORDER BY CASE status WHEN 'awaiting_approval' THEN 0 ELSE 1 END, updated_at DESC`),
    env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e WHERE status IN ('queued','running','waiting') ORDER BY updated_at DESC`),
    explainersOf(env),
    ideasOf(env),
    env.DB.prepare("SELECT slug, name, status, detail, run_by, updated_at FROM shows WHERE kind = 'series' AND status <> 'ready' ORDER BY updated_at DESC"),
    env.DB.prepare(`SELECT (SELECT COUNT(*) FROM posts WHERE status IN ('scheduled','uploading') OR (status = 'uploaded' AND slot_at > ?1)) AS planned,
      (SELECT COUNT(*) FROM posts WHERE status = 'uploaded' AND slot_at <= ?1 AND slot_at > ?2) + (SELECT COUNT(*) FROM videos WHERE status = 'published' AND updated_at > ?2) AS posted`).bind(now(), since),
  ]);
  const [pc, explainers, posts] = await Promise.all([pcStatus(env), attention(env), comingPosts(env)]);
  const isStuck = (e: EpisodeRow) => ["stopped", "failed"].includes(e.status);
  const waiting = mine.results as unknown as EpisodeRow[];
  const review = waiting.filter((e) => !isStuck(e)), stuck = waiting.filter(isStuck);
  // what has gone quiet moves from "Being made" to "Needs a hand"
  const chip = (cls: string, words: string) => `<p style="margin:6px 0"><span class="chip ${cls}">${words}</span></p>`;
  const cards = [
    ...(running.results as unknown as EpisodeRow[]).map((e) => ({ silent: quiet(e, pc.signals), failed: false, html: runCard(e, pc) })),
    ...(making.results as any[]).map((t) => {
      const silent = quietExplainer(t, pc.signals), on = t.status === "making";
      return { silent, failed: false, html: `<div class="card"><h3><a href="${t.video ? `/videos/${t.video}` : `/topics/${t.id}`}">${esc(t.title)}</a></h3><small>Explainer</small>${silent ? chip("stopped", silent.chip) : chip(on ? "running" : "", on ? "Being made" : "In line")}${roadCard(whereTopic(t.status, t.progress, silent))}</div>` };
    }),
    ...(building.results as any[]).map((x) => {
      const silent = quiet(x, pc.signals), failed = x.status === "failed";
      return { silent, failed, html: `<div class="card"><h3><a href="/projects/${esc(x.slug)}">${esc(x.name)}</a></h3><small>New show</small>${silent ? chip("stopped", silent.chip) : chip(failed ? "failed" : "running", failed ? "Failed" : "Being set up")}${roadCard(showWhere(x, pc))}</div>` };
    }),
  ];
  const moving = cards.filter((c) => !c.silent), silentCards = cards.filter((c) => c.silent).map((c) => c.html).join("");
  const nReview = review.length + explainers.toReview, nMaking = moving.filter((c) => !c.failed).length;
  const { planned, posted } = tally.results[0] as { planned: number; posted: number };

  const title = nReview ? `${count(nReview, "video")} ready to watch` : nMaking ? `${count(nMaking, "thing")} in the making` : "What shall we make next?";
  const s = engineWords(pc);
  const cta = nReview ? `<a class="btn" href="#review">Review ${nReview === 1 ? "it" : "them"}</a> <a class="btn alt" href="/new">Create</a>` : `<a class="btn" href="/new">Create a video</a>`;
  const hero = `<section class="hero"><h1>${title}</h1><p><span class="live ${s.dot}"></span>${esc(s.text)}</p><div class="row">${cta}${["stuck", "soon"].includes(pc.state) && pc.button ? `<form method="post" action="/engine/start"><button class="btn alt">Start the cloud now</button></form>` : ""}</div></section>
    <div class="flow"><a href="#making"><b>${nMaking}</b>Being made</a><a href="#review"${nReview ? ' class="hot"' : ""}><b>${nReview}</b>To review</a><a href="/calendar"><b>${planned}</b>Scheduled</a><a href="/results"><b>${posted}</b>Posted, 30 days</a></div>`;

  const making2 = moving.map((c) => c.html).join("");
  const grid = (x: string) => `<div class="grid">${x}</div>`;
  return page("Home", "/", `${live("top", hero)}
    ${live("work", `<h2 id="review">To review</h2>${review.length || explainers.review ? grid(review.map((e) => runCard(e, pc)).join("") + explainers.review) : `<p class="muted">Nothing waiting for approval. Finished videos land here for you to watch.</p>`}
    ${stuck.length || silentCards || explainers.problems ? `<h2>Needs a hand</h2>${grid(stuck.map((e) => runCard(e, pc)).join("") + silentCards + explainers.problems)}` : ""}
    <h2 id="making">Being made</h2>${making2 ? grid(making2) : `<p class="muted">Nothing is being made right now.</p>`}`)}
    ${ideas.results.length ? `<h2>Ideas ready to make</h2>${ideaCards((ideas.results as any[]).slice(0, 3))}` : ""}
    <h2>Going out next</h2>${posts ? `<div class="list">${posts}</div>` : `<p class="muted">Nothing is scheduled. Approve a video and it takes the next free posting time.</p>`}
    ${await budgetHtml(env)}`, { msg, heading: false, poll: cards.length ? 10 : 60 });
}

// ---------- Activity ----------

// what an entry is about is in the first letter of its ref (see migrations/0013); these are the ones each line of work has
const LINES: [string, string, string][] = [["", "Everything", "escjtr"], ["shows", "Shows", "esc"], ["explainers", "Explainers", "tjr"]];
const PER_PAGE = 100;

/** Everything that happened, newest first, with who did it. */
async function activityPage(env: Env, line: string, asked: number): Promise<Response> {
  const [key, , refs] = LINES.find(([k]) => k === line) ?? LINES[0], n = Number.isInteger(asked) && asked > 1 ? Math.min(asked, 10_000) : 1;
  const found = (await env.DB.prepare(`SELECT l.*, CASE substr(ref, 1, 1) WHEN 'e' THEN (SELECT COALESCE(NULLIF(post_title, ''), title) FROM episodes WHERE id = substr(ref, 3))
      WHEN 's' THEN (SELECT name FROM shows WHERE slug = substr(ref, 3)) WHEN 't' THEN (SELECT title FROM topics WHERE id = CAST(substr(ref, 3) AS INTEGER)) END AS title,
      (SELECT w.name FROM episodes e JOIN shows w ON w.slug = e.series WHERE ref LIKE 'e:%' AND e.id = substr(ref, 3)) AS show_name
    FROM (SELECT * FROM (SELECT id, ref, kind, author, status, text, created_at FROM activity WHERE kind <> 'reply'
        UNION ALL SELECT id, 'e:' || episode, 'comment', author, '', text, created_at FROM episode_comments)
      WHERE instr(?1, substr(ref, 1, 1)) ORDER BY created_at DESC, id DESC, kind LIMIT ?2 OFFSET ?3) l ORDER BY created_at DESC, id DESC, kind`)
    .bind(refs, PER_PAGE + 1, (n - 1) * PER_PAGE).all<Activity & { title: string | null; show_name: string | null }>()).results;
  const one = (a: (typeof found)[number]) => {
    const id = a.ref.slice(2), about: Record<string, [string, string, string]> = {
      e: [`/episodes/${encodeURIComponent(id)}`, a.title || id, a.show_name || "Episode"], s: [`/projects/${encodeURIComponent(id)}`, a.title || id, "Show"], c: ["/", "The cloud", "Shows"],
      t: [`/topics/${encodeURIComponent(id)}`, a.title || `Topic ${id}`, "Explainer"], r: ["/comments", "A YouTube reply", "Explainers"], j: ["/topics", JOBS[id] ?? id, "Explainers"] };
    const [href, title, kind] = about[a.ref[0]];
    // entries from before names were kept: a person's own step has none to show, the rest are the cloud's
    const name = a.author || (["owner", "queued"].includes(a.status) ? "" : "The cloud"), who = name.charAt(0).toUpperCase() + name.slice(1);
    const bad = ["failed", "stopped"].includes(a.status) ? "Went wrong" : a.status === "needs_attention" ? "Needs a look" : "";
    return `<div class="item"><span class="when">${esc(when(a.created_at).split(", ")[1])}</span><div class="body"><a class="t" href="${href}">${esc(title)}</a>${bad ? ` <span class="chip failed">${bad}</span>` : ""}<br>${a.kind === "comment" ? `“${esc(a.text)}”` : esc(a.text)}<br><small>${who ? `${esc(who)} · ` : ""}${esc(kind)}</small></div></div>`;
  };
  const days = new Map<string, string>();
  for (const a of found.slice(0, PER_PAGE)) { const day = when(a.created_at).split(", ")[0]; days.set(day, (days.get(day) ?? "") + one(a)); }
  const to = (k: string, p: number) => { const q = new URLSearchParams({ ...(k ? { line: k } : {}), ...(p > 1 ? { page: String(p) } : {}) }).toString(); return `/activity${q ? `?${esc(q)}` : ""}`; };
  return page("Activity", "/activity", `<p class="lead">Everything that happened and who did it. Times are Dhaka time.</p>
    <div class="scroll">${LINES.map(([k, label]) => `<a class="pill${k === key ? " on" : ""}" href="${to(k, 1)}"${k === key ? ' aria-current="true"' : ""}>${label}</a>`).join("")}</div>
    ${live("feed", [...days].map(([day, rows]) => `<h2>${esc(day)}</h2><div class="list">${rows}</div>`).join("") || `<p class="muted">Nothing here yet.</p>`)}
    <div class="row">${n > 1 ? `<a class="btn" href="${to(key, n - 1)}">Newer</a>` : ""}${found.length > PER_PAGE ? `<a class="btn" href="${to(key, n + 1)}">Older</a>` : ""}</div>`, { poll: n === 1 ? 30 : undefined });
}

// ---------- Library ----------

async function library(env: Env, msg: string): Promise<Response> {
  const [eps, vids] = await env.DB.batch([
    env.DB.prepare(`SELECT e.id, e.title, e.status, e.series, e.updated_at, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e ORDER BY updated_at DESC LIMIT 100`),
    env.DB.prepare("SELECT id, slug, status, metadata, updated_at FROM videos ORDER BY id DESC LIMIT 100"),
  ]);
  const item = (href: string, src: string, title: string, kind: string, status: string, words: string) =>
    `<div class="item">${thumb(href, src, title)}<div class="body"><a class="t" href="${href}">${esc(title)}</a><br><small>${esc(kind)}</small><br><span class="chip ${esc(status)}">${esc(words)}</span></div></div>`;
  const items = [
    ...(eps.results as any[]).map((e) => ({ at: String(e.updated_at), html: item(`/episodes/${encodeURIComponent(e.id)}`, artOf(e.series, e.art, e.id), e.title || e.id, e.show_name || e.series || "Episode", e.status, STATUS_WORDS[e.status] ?? e.status) })),
    ...(vids.results as any[]).map((v) => {
      let title = v.slug || `Video ${v.id}`;
      try { title = JSON.parse(v.metadata).title || title; } catch { /* keep slug */ }
      return { at: String(v.updated_at), html: item(`/videos/${v.id}`, "", title, "Explainer", v.status, VIDEO_WORDS[v.status] ?? v.status) };
    }),
  ].sort((a, b) => b.at.localeCompare(a.at));
  return page("Library", "/library", (items.length ? `<div class="list">${items.map((i) => i.html).join("")}</div>` : `<p class="muted">Nothing made yet. <a href="/new">Create your first video</a>.</p>`), { msg });
}
