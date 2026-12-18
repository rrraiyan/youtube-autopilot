// Sitcom episodes: owner pages under /episodes and engine API under /api/episodes.
// Added next to Raiyan's explainer pages; it reads and writes only the episodes table (plus a row in
// decisions when the owner approves or rejects), so nothing of the explainer side changes.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { esc } from "./pages";

export const STAGES = ["script", "logic", "voices", "render", "done"];
export const STATUSES = ["running", "waiting", "stopped", "failed", "awaiting_approval", "approved", "rejected"];
const LOG_KEEP = 20_000; // characters of log kept per episode
const ID = /^[A-Za-z0-9._-]{1,80}$/;

export interface EpisodeRow {
  id: string; series: string; title: string; episode_file: string; stage: string; status: string; detail: string;
  log: string; logic_report: string; video_url: string; rerun: number; note: string; created_at: string; updated_at: string;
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
    const rows = await env.DB.prepare("SELECT id, episode_file, stage, status, rerun FROM episodes ORDER BY updated_at DESC").all();
    return json({ episodes: rows.results });
  }
  if (!ID.test(id)) return json({ error: "bad episode id" }, 400);
  if (request.method === "GET") {
    const row = await env.DB.prepare("SELECT id, episode_file, stage, status, rerun FROM episodes WHERE id = ?").bind(id).first();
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
  row.updated_at = t;
  await env.DB.prepare(
    `INSERT INTO episodes (id, series, title, episode_file, stage, status, detail, log, logic_report, video_url, rerun, note, created_at, updated_at)
     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
     ON CONFLICT(id) DO UPDATE SET series=excluded.series, title=excluded.title, episode_file=excluded.episode_file,
       stage=excluded.stage, status=excluded.status, detail=excluded.detail, log=excluded.log, logic_report=excluded.logic_report,
       video_url=excluded.video_url, rerun=excluded.rerun, updated_at=excluded.updated_at`,
  ).bind(row.id, row.series, row.title, row.episode_file, row.stage, row.status, row.detail, row.log, row.logic_report,
    row.video_url, row.rerun, row.note, row.created_at, row.updated_at).run();
  return json({ ok: true, status: row.status, rerun: row.rerun });
}

// ---------- owner pages ----------

const CSS = `body{font-family:system-ui,sans-serif;margin:0;padding:0 12px 40px;max-width:720px;margin-inline:auto;line-height:1.4;color:#222}
nav a{display:inline-block;margin:8px 10px 8px 0}h1{font-size:1.3em}h2{font-size:1.1em;margin-top:1.6em}
.card{border:1px solid #ccc;border-radius:6px;padding:10px;margin:10px 0}.msg{background:#eef6ff;border:1px solid #9bc;padding:8px;border-radius:6px}
.bad{color:#a00}.ok{color:#070}video{width:100%;max-height:60vh;background:#000}
pre{white-space:pre-wrap;background:#f6f6f6;padding:8px;border-radius:6px;font-size:.85em;max-height:50vh;overflow:auto}
textarea{width:100%;box-sizing:border-box;font:inherit;padding:6px;min-height:4em}button{font:inherit;padding:8px 12px;margin:4px 4px 4px 0}
.steps span{display:inline-block;padding:2px 8px;margin:2px;border-radius:10px;background:#eee}.steps .now{background:#cde}.steps .past{background:#dfd}
small,.muted{color:#666}`;

function layout(title: string, body: string, msg = ""): Response {
  return new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(title)}</title><style>${CSS}</style></head><body>
<nav><a href="/">Needs attention</a><a href="/videos">Videos</a><a href="/topics">Topics</a><a href="/comments">Comments</a><a href="/settings">Settings</a><a href="/episodes"><b>Episodes</b></a></nav>
${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>${esc(title)}</h1>${body}</body></html>`, {
    headers: {
      "content-type": "text/html; charset=utf-8",
      "content-security-policy": "default-src 'none'; style-src 'unsafe-inline'; media-src https:; img-src https:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
      "x-content-type-options": "nosniff", "cache-control": "no-store",
    },
  });
}

const redirect = (path: string, msg = ""): Response =>
  new Response(null, { status: 303, headers: { location: msg ? `${path}?msg=${encodeURIComponent(msg)}` : path, "cache-control": "no-store" } });

const button = (action: string, label: string): string =>
  `<form method="post" action="${esc(action)}" style="display:inline"><button>${esc(label)}</button></form>`;

const STATUS_WORDS: Record<string, string> = {
  running: "Running", waiting: "Waiting (will carry on by itself)", stopped: "Stopped, needs you", failed: "Failed",
  awaiting_approval: "Ready for your approval", approved: "Approved", rejected: "Rejected",
};

const steps = (stage: string): string => {
  const at = STAGES.indexOf(stage);
  const names = ["Script", "Logic check", "Voices", "Video", "Done"];
  return `<div class="steps">${STAGES.map((s, i) => `<span class="${i < at ? "past" : i === at ? "now" : ""}">${names[i]}</span>`).join("")}</div>`;
};

/** Owner side, called after sign-in. Returns null when the path is not an episodes path. */
export async function handleEpisodePages(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  if (path !== "/episodes" && !path.startsWith("/episodes/")) return null;
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && path === "/episodes") return list(env, msg);
  let m: RegExpExecArray | null;
  if (request.method === "GET" && (m = /^\/episodes\/([^/]+)$/.exec(path))) return page(env, decodeURIComponent(m[1]), msg);
  if (request.method === "POST" && (m = /^\/episodes\/([^/]+)\/(approve|reject|rerun|note)$/.exec(path))) {
    return act(request, env, decodeURIComponent(m[1]), m[2]);
  }
  return new Response("Not found", { status: 404 });
}

async function list(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM episodes ORDER BY updated_at DESC LIMIT 100").all<EpisodeRow>()).results;
  const cards = rows.map((e) => `<div class="card"><a href="/episodes/${encodeURIComponent(e.id)}"><b>${esc(e.title || e.id)}</b></a>
    <small class="muted">${esc(e.series)} · ${esc(e.id)}</small><br>${esc(STATUS_WORDS[e.status] ?? e.status)}${e.rerun ? " · rerun asked" : ""}
    ${steps(e.stage)}<small class="muted">${esc(e.detail)}</small></div>`).join("");
  return layout("Episodes", cards || `<p class="muted">No episodes yet. They appear here as soon as a run starts.</p>`, msg);
}

async function page(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return layout("Not found", `<p><a href="/episodes">Back to episodes</a></p>`, msg);
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const video = e.video_url ? `<video controls preload="metadata" src="${esc(e.video_url)}"></video>` : `<p class="muted">No video online yet.</p>`;
  const decide = ["approved", "rejected"].includes(e.status) ? "" : button(`${base}/approve`, "Approve") + button(`${base}/reject`, "Reject");
  const body = `<p><b>${esc(STATUS_WORDS[e.status] ?? e.status)}</b> <small class="muted">updated ${esc(e.updated_at.slice(0, 16).replace("T", " "))} UTC</small></p>
    ${steps(e.stage)}<p>${esc(e.detail)}</p>${video}
    <p>${decide}${button(`${base}/rerun`, e.rerun ? "Rerun asked (ask again)" : "Rerun")}</p>
    <form method="post" action="${base}/note"><textarea name="note" placeholder="Notes for the next run">${esc(e.note)}</textarea><button>Save note</button></form>
    <h2>Logic report</h2>${e.logic_report ? `<pre>${esc(e.logic_report)}</pre>` : `<p class="muted">Not sent yet.</p>`}
    <h2>Log</h2><pre>${esc(e.log.split("\n").slice(-80).join("\n")) || "(empty)"}</pre>
    <p><a href="/episodes">Back to episodes</a></p>`;
  return layout(e.title || e.id, body, msg);
}

async function act(request: Request, env: Env, id: string, action: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  const base = `/episodes/${encodeURIComponent(id)}`;
  const t = now();
  const record = (act: string, after: string, note = "") =>
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, ?, ?, ?)")
      .bind(id, act, e.status, after, note, t);
  if (action === "approve" || action === "reject") {
    const status = action === "approve" ? "approved" : "rejected";
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET status = ?, updated_at = ? WHERE id = ?").bind(status, t, id), record(action, status)]);
    return redirect(base, action === "approve" ? "Approved." : "Rejected.");
  }
  if (action === "note") {
    let note = "";
    try {
      note = String((await request.formData()).get("note") ?? "").slice(0, 4000);
    } catch { /* empty note */ }
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET note = ?, updated_at = ? WHERE id = ?").bind(note, t, id), record("note", "", note)]);
    return redirect(base, "Note saved.");
  }
  // rerun: flag it for the PC runner, and start the cloud job when GitHub is connected
  await env.DB.batch([env.DB.prepare("UPDATE episodes SET rerun = 1, updated_at = ? WHERE id = ?").bind(t, id), record("edit", "rerun")]);
  const cloud = await dispatchEpisode(env, e);
  return redirect(base, cloud ?? "Rerun asked. The runner on the PC picks it up within a few minutes.");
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
