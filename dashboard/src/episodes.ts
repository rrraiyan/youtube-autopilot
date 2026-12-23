// Sitcom episodes: owner pages under /episodes and engine API under /api/episodes.
// Added next to Raiyan's explainer pages; it reads and writes only the episodes table (plus a row in
// decisions when the owner approves or rejects), so nothing of the explainer side changes.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { esc, notFound } from "./pages";
import { ON_YOUTUBE, schedule, slotNote, unschedule, when } from "./posts";
import { shortsHtml } from "./shorts";
import { CSP, FOOT, libraryTabs, masthead, THEME_CSS } from "./theme";

export const STAGES = ["script", "logic", "voices", "render", "done"];
export const STATUSES = ["queued", "running", "waiting", "stopped", "failed", "awaiting_approval", "approved", "rejected"];
const LOG_KEEP = 20_000; // characters of log kept per episode
const ID = /^[A-Za-z0-9._-]{1,80}$/;

export interface EpisodeRow {
  id: string; brief?: string; created_by?: string; series: string; title: string; episode_file: string; stage: string; status: string; detail: string;
  log: string; logic_report: string; video_url: string; rerun: number; resume?: number; shorts_waiting?: number; post_title?: string; post_description?: string; post_tags?: string; note: string; created_at: string; updated_at: string;
}

const json = (data: unknown, status = 200): Response =>
  new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });
const str = (v: unknown): string | undefined => (typeof v === "string" ? v : undefined);

/** Engine side. Returns null when the path is not an episodes path. */
export async function handleEpisodesApi(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/api\/episodes(?:\/([^/]+))?$/.exec(url.pathname);
  if (!m) return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const id = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !id) {
    const rows = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, brief, updated_at FROM episodes ORDER BY updated_at DESC").all();
    return json({ episodes: rows.results });
  }
  if (!ID.test(id)) return json({ error: "bad episode id" }, 400);
  if (request.method === "GET") {
    const row = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, brief, updated_at FROM episodes WHERE id = ?").bind(id).first();
    return row ? json(row) : json({ error: "not found" }, 404);
  }
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any;
  try {
    body = await request.json();
  } catch {
    return json({ error: "body must be JSON" }, 400);
  }
  if (!body || typeof body !== "object" || Array.isArray(body)) return json({ error: "body must be an object" }, 400);
  if (body.stage !== undefined && !STAGES.includes(body.stage)) return json({ error: "bad stage" }, 400);
  if (body.status !== undefined && !STATUSES.includes(body.status)) return json({ error: "bad status" }, 400);
  if (body.video_url !== undefined && !/^(https:\/\/|$)/.test(String(body.video_url))) return json({ error: "video_url must be https" }, 400);

  const t = now();
  const old = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  const row: EpisodeRow = old ? { ...old } : {
    id, series: "", title: "", episode_file: "", stage: "script", status: "running", detail: "", log: "",
    logic_report: "", video_url: "", rerun: 0, note: "", created_at: t, updated_at: t,
  };
  for (const k of ["series", "title", "episode_file", "stage", "status", "detail", "logic_report", "video_url"] as const) {
    const v = str(body[k]);
    if (v !== undefined) row[k] = v;
  }
  // the engine must not undo the owner's decision; a new run (stage script/logic) starts the review again
  if (old && (old.status === "approved" || old.status === "rejected") && !["script", "logic"].includes(row.stage)) {
    row.status = old.status;
  }
  const add = str(body.log_append);
  if (add) row.log = (row.log + add + (add.endsWith("\n") ? "" : "\n")).slice(-LOG_KEEP);
  if (body.rerun_taken === true) row.rerun = 0;
  if (body.resume_taken === true) row.resume = 0;
  row.updated_at = t;
  await env.DB.prepare(
    `INSERT INTO episodes (id, series, title, episode_file, stage, status, detail, log, logic_report, video_url, rerun, note, created_at, updated_at)
     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
     ON CONFLICT(id) DO UPDATE SET series=excluded.series, title=excluded.title, episode_file=excluded.episode_file,
       stage=excluded.stage, status=excluded.status, detail=excluded.detail, log=excluded.log, logic_report=excluded.logic_report,
       video_url=excluded.video_url, rerun=excluded.rerun, updated_at=excluded.updated_at`,
  ).bind(row.id, row.series, row.title, row.episode_file, row.stage, row.status, row.detail, row.log, row.logic_report,
    row.video_url, row.rerun, row.note, row.created_at, row.updated_at).run();
  if (body.resume_taken === true) await env.DB.prepare("UPDATE episodes SET resume = 0 WHERE id = ?").bind(id).run();
  return json({ ok: true, status: row.status, rerun: row.rerun });
}

/** POST /api/engine: the PC watcher says it is alive (every minute). */
export async function handleEngineStatus(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/engine") return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any = {};
  try { body = await request.json(); } catch { /* empty is fine */ }
  const usage = Array.isArray(body?.usage) ? JSON.stringify(body.usage.slice(0, 5)).slice(0, 1000) : "[]";
  await env.DB.prepare("INSERT INTO engine_status (id, seen_at, detail, usage) VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET seen_at = excluded.seen_at, detail = excluded.detail, usage = excluded.usage")
    .bind(now(), String(body?.detail ?? "").slice(0, 200), usage).run();
  return json({ ok: true });
}

const PC_OFFLINE_AFTER = 5 * 60_000;

/** Whether the PC's watcher checked in recently. */
export async function pcStatus(env: Env): Promise<{ online: boolean; seen: string }> {
  const r = await env.DB.prepare("SELECT seen_at FROM engine_status WHERE id = 1").first<{ seen_at: string }>();
  const seen = r?.seen_at ?? "";
  return { online: !!seen && Date.now() - Date.parse(seen) < PC_OFFLINE_AFTER, seen };
}

/** What is left today of each free service, as counted on the PC. */
export async function budgetHtml(env: Env): Promise<string> {
  let list: any[] = [];
  try { list = JSON.parse((await env.DB.prepare("SELECT usage FROM engine_status WHERE id = 1").first<{ usage: string }>())?.usage || "[]"); } catch { /* none yet */ }
  const bars = list.filter((u) => u && Number(u.limit) > 0).map((u) => {
    const past = Date.parse(u.resets) < Date.now(); // the PC has been off since the last reset
    const used = past ? 0 : Math.max(0, Number(u.used) || 0), limit = Number(u.limit);
    const back = Number.isNaN(Date.parse(u.resets)) || past ? "" : ` · fresh at ${new Date(Date.parse(u.resets) + 6 * 3600_000).toISOString().slice(11, 16)}`;
    return `<div><small class="muted">${esc(String(u.label).toUpperCase())}</small><br><b>${Math.max(0, limit - used)}</b> of about ${limit} left<br><meter min="0" max="${limit}" value="${Math.min(used, limit)}"></meter><br><small class="muted">${used} used${back}</small></div>`;
  }).join("");
  return bars ? `<h2>Free allowance today</h2><div class="card strip">${bars}</div>` : "";
}

const ago = (iso: string): string => {
  const m = Math.round((Date.now() - Date.parse(iso)) / 60_000);
  if (!iso || Number.isNaN(m)) return "never";
  if (m < 2) return "just now";
  if (m < 120) return `${m} min ago`;
  if (m < 2880) return `${Math.round(m / 60)} hours ago`;
  return `${Math.round(m / 1440)} days ago`;
};

export function pcBanner(pc: { online: boolean; seen: string }): string {
  return pc.online
    ? `<p class="pc on">● The PC is on and working <small>(checked in ${esc(ago(pc.seen))})</small></p>`
    : `<p class="pc off">○ The PC is off or not running the watcher <small>(last seen ${esc(ago(pc.seen))})</small>. Nothing starts or moves until it is back; your taps are saved and run then.</p>`;
}

const form = (action: string, label: string, cls = ""): string =>
  `<form method="post" action="${esc(action)}" style="display:inline"><button${cls ? ` class="${cls}"` : ""}>${esc(label)}</button></form>`;

/** The buttons a run needs right now: approve a finished one, continue or start over a stopped one. */
export function runActions(e: EpisodeRow): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const b: string[] = [];
  if (e.status === "awaiting_approval") b.push(form(`${base}/approve`, "✓ Approve", "go"), form(`${base}/reject`, "✗ Reject"));
  if (["stopped", "failed"].includes(e.status)) {
    b.push(e.resume ? `<span class="chip running">Continue asked</span>` : form(`${base}/continue`, "▶ Continue", "go"));
  }
  if (!["queued", "running", "waiting"].includes(e.status)) {
    b.push(e.rerun ? `<span class="chip running">Start over asked</span>` : form(`${base}/rerun`, "↻ Start over"));
  }
  return b.length ? `<div class="row">${b.join("")}</div>` : "";
}

/** One run as a card, with its steps and buttons. */
export function runCard(e: EpisodeRow, pcOnline = true, extra = ""): string {
  const asleep = !pcOnline && ["queued", "running", "waiting"].includes(e.status);
  const chip = asleep ? `<span class="chip stopped">Paused, PC is off</span>` : `<span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>`;
  return `<div class="card"><a href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b></a> ${chip}
    ${steps(e.stage)}<small class="muted">${esc(e.detail)}</small>${extra}${e.shorts_waiting ? `<br><a class="pill" href="/episodes/${encodeURIComponent(e.id)}#shorts">▶ ${e.shorts_waiting} Short${e.shorts_waiting === 1 ? "" : "s"} to approve</a>` : ""}${runActions(e)}</div>`;
}

// ---------- owner pages ----------

function layout(title: string, body: string, msg = "", path = "/episodes"): Response {
  return new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${THEME_CSS}</style></head><body>
${masthead(path)}
${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${body}${FOOT}</body></html>`, {
    headers: { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" },
  });
}

const redirect = (path: string, msg = "", hash = ""): Response =>
  new Response(null, { status: 303, headers: { location: `${msg ? `${path}?msg=${encodeURIComponent(msg)}` : path}${hash}`, "cache-control": "no-store" } });

const button = (action: string, label: string): string =>
  `<form method="post" action="${esc(action)}" style="display:inline"><button>${esc(label)}</button></form>`;

export const STATUS_WORDS: Record<string, string> = {
  queued: "Queued, starts within a minute", running: "Running", waiting: "Waiting (will carry on by itself)", stopped: "Stopped, needs you", failed: "Failed",
  awaiting_approval: "Ready for your approval", approved: "Approved", rejected: "Rejected",
};

export const steps = (stage: string): string => {
  const at = STAGES.indexOf(stage);
  const names = ["Script", "Logic check", "Voices", "Video", "Done"];
  return `<div class="steps">${STAGES.map((s, i) => `<span class="${i < at ? "past" : i === at ? "now" : ""}">${names[i]}</span>`).join("")}</div>`;
};

/** Owner side, called after sign-in. Returns null when the path is not an episodes path. */
export async function handleEpisodePages(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  if (path !== "/episodes" && !path.startsWith("/episodes/")) return null;
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && path === "/episodes") return list(env, msg);
  let m: RegExpExecArray | null;
  if (request.method === "GET" && (m = /^\/episodes\/([^/]+)$/.exec(path))) return page(env, decodeURIComponent(m[1]), msg);
  if (request.method === "POST" && (m = /^\/episodes\/([^/]+)\/(approve|reject|rerun|continue|note|comment|texts)$/.exec(path))) {
    return act(request, env, decodeURIComponent(m[1]), m[2], who);
  }
  return notFound("/episodes", "Back to episodes");
}

async function list(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM episodes ORDER BY updated_at DESC LIMIT 100").all<EpisodeRow>()).results;
  const cards = rows.map((e) => `<div class="card"><a href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b></a>
    <small class="muted">${esc(e.series)} · ${esc(e.id)}</small><br>${esc(STATUS_WORDS[e.status] ?? e.status)}${e.rerun ? " · rerun asked" : ""}
    ${steps(e.stage)}<small class="muted">${esc(e.detail)}</small></div>`).join("");
  return layout("Sitcom episodes", libraryTabs("/episodes") + (cards || `<p class="muted">No episodes yet. Start one from <a href="/new">New</a>.</p>`), msg, "/library");
}

export async function commentsHtml(env: Env, id: string, action: string): Promise<string> {
  const rows = (await env.DB.prepare("SELECT * FROM episode_comments WHERE episode = ? ORDER BY id").bind(id).all<any>()).results;
  const list = rows.map((c) => `<div class="comment"><b>${esc(c.author)}</b> <small class="muted">${esc(when(c.created_at))}</small><p>${esc(c.text)}</p></div>`).join("");
  return `${list || `<p class="muted">No comments yet.</p>`}<form method="post" action="${esc(action)}"><textarea name="text" required maxlength="2000" rows="3" placeholder="What worked, what didn't, what should happen next"></textarea><button>Add comment</button></form>`;
}

const postTexts = (e: EpisodeRow, base: string): string => e.post_title ? `<h2>Full episode: texts for YouTube</h2><form method="post" action="${base}/texts" class="card">
    <label>Title<input type="text" name="title" required maxlength="100" value="${esc(e.post_title)}"></label>
    <label>Description<textarea name="description" rows="3" maxlength="4000">${esc(e.post_description ?? "")}</textarea></label>
    <label>Hashtags<input type="text" name="tags" maxlength="300" value="${esc(e.post_tags ?? "")}"></label><button>Save texts</button></form>` : "";

async function page(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return notFound("/episodes", "Back to episodes");
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const video = e.video_url ? `<video controls preload="metadata" src="${esc(e.video_url)}"></video>` : `<p class="${e.status === "awaiting_approval" ? "msg" : "muted"}">${e.stage === "done" ? "The full episode is only on the PC, so it can't be played here yet. Watch it there before you approve it." : "No video yet."}</p>`;
  const body = `<p style="text-align:center"><span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span> <small class="muted">updated ${esc(when(e.updated_at))}, Dhaka time</small></p>
    ${steps(e.stage)}<p>${esc(e.detail)}</p>${video}
    ${e.brief ? `<div class="card"><small class="muted">THE IDEA${e.created_by ? ` · from ${esc(e.created_by)}` : ""}</small><p>${esc(e.brief)}</p></div>` : ""}
    ${runActions(e)}
    ${postTexts(e, base)}${await shortsHtml(env, e.id)}
    <h2 id="comments">Comments</h2>${await commentsHtml(env, e.id, `${base}/comment`)}
    <h2>Logic report</h2>${e.logic_report ? `<pre>${esc(e.logic_report)}</pre>` : `<p class="muted">Not sent yet.</p>`}
    <h2>Log</h2><pre>${esc(e.log.split("\n").slice(-80).join("\n")) || "(empty)"}</pre>
    <p>${e.series ? `<a href="/projects/${esc(e.series)}">Back to the show</a> · ` : ""}<a href="/episodes">All episodes</a></p>`;
  return layout(e.title || e.id, body, msg);
}

async function act(request: Request, env: Env, id: string, action: string, who = ""): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  const base = `/episodes/${encodeURIComponent(id)}`;
  const t = now();
  const by = who.startsWith("invite:") ? who.slice(7) : "owner";
  const record = (act: string, after: string, note = "") =>
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, ?, ?, ?)")
      .bind(id, act, e.status, after, note ? `${by}: ${note}` : `by ${by}`, t);
  if (action === "comment") {
    let text = "";
    try {
      text = String((await request.formData()).get("text") ?? "").trim().slice(0, 2000);
    } catch { /* empty */ }
    if (!text) return redirect(base, "Write something first.");
    await env.DB.prepare("INSERT INTO episode_comments (episode, author, text, created_at) VALUES (?, ?, ?, ?)").bind(id, by, text, t).run();
    return redirect(base, "Comment added.", "#comments");
  }
  if (action === "approve" || action === "reject") {
    const status = action === "approve" ? "approved" : "rejected";
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET status = ?, updated_at = ? WHERE id = ?").bind(status, t, id), record(action, status),
      // a finished episode changes what should come next: ask for fresh ideas for its show
      env.DB.prepare("UPDATE shows SET ideas_wanted = 1 WHERE slug = ?").bind(e.series)]);
    if (action === "approve") return redirect(base, `Approved.${slotNote(await schedule(env, e.series, id, 0))}`);
    return redirect(base, `Rejected.${(await unschedule(env, id, 0)) ? "" : ON_YOUTUBE}`);
  }
  if (action === "texts") {
    let f = new FormData();
    try { f = await request.formData(); } catch { /* handled below */ }
    const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
    if (!get("title", 100)) return redirect(base, "The episode needs a title.");
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET post_title = ?, post_description = ?, post_tags = ?, updated_at = ? WHERE id = ?")
      .bind(get("title", 100), get("description", 4000), get("tags", 300).replace(/[#<>,]/g, " ").replace(/\s+/g, " ").trim(), t, id), record("edit", "texts")]);
    return redirect(base, "Saved.");
  }
  if (action === "note") {
    let note = "";
    try {
      note = String((await request.formData()).get("note") ?? "").slice(0, 4000);
    } catch { /* empty note */ }
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET note = ?, updated_at = ? WHERE id = ?").bind(note, t, id), record("note", "", note)]);
    return redirect(base, "Note saved.");
  }
  if (action === "continue") {
    if (!["stopped", "failed"].includes(e.status)) return redirect(base, "It is not stopped, so there is nothing to continue.");
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET resume = 1, updated_at = ? WHERE id = ?").bind(t, id), record("edit", "continue")]);
    const pc = await pcStatus(env);
    return redirect(base, pc.online ? "Continue asked. The PC picks it up within a minute, from where it stopped." : "Continue asked. The PC is off; it continues as soon as the PC is back.");
  }
  // rerun (Start over): flag it for the PC runner, and start the cloud job when GitHub is connected
  await env.DB.batch([env.DB.prepare("UPDATE episodes SET rerun = 1, updated_at = ? WHERE id = ?").bind(t, id), record("edit", "rerun")]);
  const cloud = await dispatchEpisode(env, e);
  return redirect(base, cloud ?? "Start over asked. The PC starts a fresh run within a minute.");
}

/** Starts the cloud episode job if GitHub is connected. Returns a message, or null when not connected. */
async function dispatchEpisode(env: Env, e: EpisodeRow): Promise<string | null> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO || !e.episode_file) return null;
  try {
    const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/sitcom-episode.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "youtube-autopilot-dashboard", "content-type": "application/json" },
      body: JSON.stringify({ ref: env.GITHUB_REF || "main", inputs: { episode: e.episode_file, run_id: e.id } }),
    });
    return res.ok ? "Rerun started in the cloud." : `Rerun asked; the cloud job refused (status ${res.status}), so the PC runner will do it.`;
  } catch {
    return "Rerun asked; GitHub could not be reached, so the PC runner will do it.";
  }
}
