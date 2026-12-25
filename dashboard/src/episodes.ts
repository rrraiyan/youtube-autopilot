// Sitcom episodes: owner pages under /episodes and engine API under /api/episodes.
// Added next to Raiyan's explainer pages; it reads and writes only the episodes table (plus a row in
// decisions when the owner approves or rejects), so nothing of the explainer side changes.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { ON_YOUTUBE, schedule, slotNote, unschedule, when } from "./posts";
import { shortsHtml } from "./shorts";
import { startShowsEngine } from "./github";
import { signedUrl } from "./store";
import { libraryTabs } from "./theme";
import { by as nameOf, count, esc, form, notFound, page as frame, redirect, thumb } from "./ui";
import { plain } from "./words";

export const STAGES = ["script", "logic", "voices", "render", "done"];
export const STATUSES = ["queued", "running", "waiting", "stopped", "failed", "awaiting_approval", "approved", "rejected"];
const LOG_KEEP = 20_000; // characters of log kept per episode
const ID = /^[A-Za-z0-9._-]{1,80}$/;

export interface EpisodeRow {
  id: string; brief?: string; created_by?: string; series: string; title: string; episode_file: string; stage: string; status: string; detail: string;
  log: string; logic_report: string; video_url: string; video_key?: string; rerun: number; resume?: number; art?: string; show_name?: string; shorts_waiting?: number; post_title?: string; post_description?: string; post_tags?: string; note: string; created_at: string; updated_at: string;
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

  // only this episode's own files can be named, since the dashboard makes viewing links for them
  const folder = `episodes/${id}/`;
  if (body.video_key !== undefined && !(typeof body.video_key === "string" && body.video_key.startsWith(folder) && /^[\w-][\w.-]*\.(mp4|webm)$/.test(body.video_key.slice(folder.length)))) {
    return json({ error: `video_key must be ${folder}<file>.mp4` }, 400);
  }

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
    // a different video from the one decided on has to be watched and decided on again
    if (old.video_key && body.video_key && body.video_key !== old.video_key) {
      row.status = "awaiting_approval";
      await unschedule(env, id, 0);
    }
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
  if (body.video_key) await env.DB.prepare("UPDATE episodes SET video_key = ? WHERE id = ?").bind(body.video_key, id).run();
  if (body.resume_taken === true) await env.DB.prepare("UPDATE episodes SET resume = 0 WHERE id = ?").bind(id).run();
  return json({ ok: true, status: row.status, rerun: row.rerun });
}

/** POST /api/engine: the engine says it is at work (every minute). */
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

const SILENT_AFTER = 5 * 60_000;

/** `button`: the dashboard may start the cloud itself. Without that, the cloud still checks for work on its own timer. */
export interface EngineState { online: boolean; seen: string; cloud: boolean; button: boolean; state: "on" | "idle" | "soon" | "stuck" }
const LATE = { button: 30 * 60_000, timer: 12 * 3600_000 }; // the timer is set for every 3 hours, but GitHub can skip or delay a turn

/** Whether the engine is working. It only runs while there is work, so silence alone is not a problem. */
export async function pcStatus(env: Env): Promise<EngineState> {
  const [st, work] = await env.DB.batch([
    env.DB.prepare("SELECT seen_at, detail FROM engine_status WHERE id = 1"),
    env.DB.prepare(`SELECT MIN(updated_at) AS since FROM (
      SELECT updated_at FROM episodes WHERE status IN ('queued','running') OR rerun = 1 OR resume = 1
      UNION ALL SELECT updated_at FROM shows WHERE status IN ('queued','building')
        OR (status = 'painting' AND detail NOT LIKE 'Waiting for the free%'))`),
  ]);
  const last = st.results[0] as { seen_at: string; detail: string } | undefined;
  const button = Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO);
  const base = { seen: last?.seen_at ?? "", cloud: last?.detail === "cloud", button };
  const since = (work.results[0] as { since: string | null } | undefined)?.since ?? "";
  if (base.seen && Date.now() - Date.parse(base.seen) < SILENT_AFTER) return { ...base, online: true, state: "on" };
  return { ...base, online: false, state: !since ? "idle" : Date.now() - Date.parse(since) < (button ? LATE.button : LATE.timer) ? "soon" : "stuck" };
}

/** The state of the engine in one sentence, and the dot beside it. */
export function engineWords(pc: EngineState): { dot: string; text: string } {
  if (pc.state === "on") return { dot: "on", text: "The cloud is working now." };
  if (pc.state === "idle") return { dot: "", text: "The cloud is ready. It starts when there is work." };
  if (pc.state === "soon") return { dot: "wait", text: pc.button ? "Your request is in. The cloud should start soon." : "Your request is saved. The cloud checks for new work by itself every few hours." };
  return { dot: "off", text: `Work has waited over ${pc.button ? "30 minutes" : "12 hours"} and the cloud hasn't started. Your requests are saved.` };
}

/** What is left today of each free service, as counted by the engine. */
export async function budgetHtml(env: Env): Promise<string> {
  let list: any[] = [];
  try { list = JSON.parse((await env.DB.prepare("SELECT usage FROM engine_status WHERE id = 1").first<{ usage: string }>())?.usage || "[]"); } catch { /* none yet */ }
  const bars = list.filter((u) => u && Number(u.limit) > 0).map((u) => {
    const past = Date.parse(u.resets) < Date.now(); // nothing has run since the last reset
    const used = past ? 0 : Math.max(0, Number(u.used) || 0), limit = Number(u.limit);
    const back = Number.isNaN(Date.parse(u.resets)) || past ? "" : ` · fresh at ${new Date(Date.parse(u.resets) + 6 * 3600_000).toISOString().slice(11, 16)}`;
    return `<div><small>${esc(String(u.label).replace(/^./, (c) => c.toUpperCase()))}</small><br><b>${Math.max(0, limit - used)}</b> of about ${limit} left<br><meter min="0" max="${limit}" value="${Math.min(used, limit)}"></meter><br><small class="muted">${used} used${back}</small></div>`;
  }).join("");
  return bars ? `<h2>Free allowance today</h2><div class="card facts">${bars}</div>` : "";
}

/** SQL for a picture that stands for an episode or show: a Short's cover if there is one, else a painted place or face. */
export const ART = (series: string, episode = ""): string => `COALESCE(${episode ? `(SELECT 's/' || c.n FROM shorts c WHERE c.episode = ${episode} AND c.cover <> '' ORDER BY c.n LIMIT 1), ` : ""}(SELECT m.kind || '/' || m.name FROM show_media m WHERE m.show = ${series} ORDER BY m.kind DESC, m.name LIMIT 1), '')`;
export const artOf = (series: string, art = "", episode = ""): string =>
  !art ? "" : art.startsWith("s/") ? `/episodes/${encodeURIComponent(episode)}/shorts/${art.slice(2)}/cover` : `/projects/${encodeURIComponent(series)}/art/${art}`;

export const STATUS_WORDS: Record<string, string> = {
  queued: "In line", running: "Being made", waiting: "Paused, carries on by itself", stopped: "Stopped, needs you", failed: "Failed",
  awaiting_approval: "Ready for your approval", approved: "Approved", rejected: "Rejected",
};

/** Parked between two turns of the engine, so nothing is being made at this moment. */
const parked = (e: EpisodeRow): boolean => e.status === "queued" || (e.status === "waiting" && /^(Waiting for a free daily|This cloud session)/.test(e.detail));

/** The buttons a run needs right now: approve a finished one, continue or start over a stopped one. */
export function runActions(e: EpisodeRow, onPage = false): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const b: string[] = [];
  if (e.status === "awaiting_approval") {
    if (!onPage) b.push(`<a class="btn main" href="${base}">Watch first</a>`);
    b.push(form(`${base}/approve`, "Approve", onPage ? "go" : ""));
    if (onPage) b.push(form(`${base}/reject`, "Reject", "no"));
  }
  if (["stopped", "failed"].includes(e.status)) {
    b.push(e.resume ? `<span class="chip running">Continue asked</span>` : form(`${base}/continue`, "Continue", "main"));
    if (!onPage) b.push(form(`${base}/reject`, "Drop it", "quiet"));
  }
  return b.length ? `<div class="row">${b.join("")}</div>` : "";
}

/** The quieter choices on an episode's own page. */
function otherActions(e: EpisodeRow): string {
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  if (parked(e)) return `<div class="row">${form(`${base}/cancel`, "Cancel this episode", "no")}</div>`;
  if (["queued", "running", "waiting"].includes(e.status)) return "";
  if (e.rerun) return `<p><span class="chip running">Start over asked</span></p>`;
  return `<details><summary>Make it again from the start</summary><p class="muted">The same story is voiced and drawn again as a new version. This one stays here.</p>${form(`${base}/rerun`, "Start over")}</details>`;
}

const STEP_NAMES: Record<string, string> = { script: "Writing the script", logic: "Checking the story", voices: "Recording the voices", render: "Drawing the video" };
/** How far a run is: four steps, with the current one named. */
export const steps = (stage: string): string => {
  const at = STAGES.indexOf(stage);
  return stage === "done" ? "" : `<div class="steps" aria-hidden="true">${STAGES.slice(0, 4).map((_, i) => `<i class="${i < at ? "past" : i === at ? "now" : ""}"></i>`).join("")}</div><p class="stepline">Step ${at + 1} of 4: ${STEP_NAMES[stage] ?? stage}</p>`;
};

const chipOf = (e: EpisodeRow, pc?: EngineState): string => pc?.state === "stuck" && ["queued", "running"].includes(e.status)
  ? `<span class="chip stopped">Held up</span>` : `<span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>`;

/** One run as a card, with its picture, steps and buttons. */
export function runCard(e: EpisodeRow, pc?: EngineState, extra = ""): string {
  const href = `/episodes/${encodeURIComponent(e.id)}`;
  return `<div class="card vid">${e.stage === "done" ? thumb(href, artOf(e.series, e.art, e.id), `Open ${e.title || e.id}`, true) : ""}<div class="in"><h3><a href="${href}">${esc(e.title || e.id)}</a></h3>
    ${e.show_name ? `<small>${esc(e.show_name)}</small>` : ""}<p style="margin:6px 0">${chipOf(e, pc)}</p>${e.status === "queued" ? "" : steps(e.stage)}${e.status === "awaiting_approval" ? "" : `<p class="muted">${esc(plain(e.detail))}</p>`}${extra}
    ${e.shorts_waiting ? `<p><a href="${href}#shorts">${count(e.shorts_waiting, "Short")} to approve</a></p>` : ""}${runActions(e)}</div></div>`;
}

// ---------- owner pages ----------

/** Owner side, called after sign-in. Returns null when the path is not an episodes path. */
export async function handleEpisodePages(request: Request, env: Env, who = ""): Promise<Response | null> {
  const url = new URL(request.url);
  const path = url.pathname;
  if (path !== "/episodes" && !path.startsWith("/episodes/")) return null;
  const msg = url.searchParams.get("msg") ?? "";
  if (request.method === "GET" && path === "/episodes") return list(env, msg);
  let m: RegExpExecArray | null;
  if (request.method === "GET" && (m = /^\/episodes\/([^/]+)$/.exec(path))) return page(env, decodeURIComponent(m[1]), msg);
  if (request.method === "POST" && (m = /^\/episodes\/([^/]+)\/(approve|reject|rerun|continue|cancel|note|comment|texts)$/.exec(path))) {
    return act(request, env, decodeURIComponent(m[1]), m[2], who);
  }
  return notFound("/episodes", "See all episodes");
}

async function list(env: Env, msg: string): Promise<Response> {
  const rows = (await env.DB.prepare(`SELECT e.*, ${ART("e.series", "e.id")} AS art, (SELECT name FROM shows w WHERE w.slug = e.series) AS show_name FROM episodes e ORDER BY updated_at DESC LIMIT 100`).all<EpisodeRow>()).results;
  const pc = await pcStatus(env);
  return frame("Episodes", "/library", libraryTabs("/episodes") + (rows.length ? `<div class="grid">${rows.map((e) => runCard(e, pc)).join("")}</div>` : `<p class="muted">No episodes yet. <a href="/new">Create the first one</a>.</p>`), { msg });
}

export async function commentsHtml(env: Env, id: string, action: string): Promise<string> {
  const rows = (await env.DB.prepare("SELECT * FROM episode_comments WHERE episode = ? ORDER BY id").bind(id).all<any>()).results;
  const list = rows.map((c) => `<div class="comment"><b>${esc(c.author)}</b> <small class="muted">${esc(when(c.created_at))}</small><p>${esc(c.text)}</p></div>`).join("");
  return `${list || `<p class="muted">No comments yet. What you write here also shapes the next episode ideas.</p>`}<form method="post" action="${esc(action)}"><textarea name="text" required maxlength="2000" rows="3" aria-label="Your comment" placeholder="What worked, what didn't, what should happen next"></textarea><button>Add comment</button></form>`;
}

const postTexts = (e: EpisodeRow, base: string): string => e.post_title ? `<details><summary>Title and description for YouTube</summary><form method="post" action="${base}/texts" class="card">
    <label>Title<input type="text" name="title" required maxlength="100" value="${esc(e.post_title)}"></label>
    <label>Description<textarea name="description" rows="3" maxlength="4000">${esc(e.post_description ?? "")}</textarea></label>
    <label>Hashtags<input type="text" name="tags" maxlength="300" value="${esc(e.post_tags ?? "")}"></label><button>Save texts</button></form></details>` : "";

/** Why there is no player on an episode's page. */
function noVideo(e: EpisodeRow): string {
  if (e.stage !== "done") return "";
  const text = e.video_key ? "The full episode is in storage, but it can't play here until the dashboard is connected to that storage."
    : "The full episode hasn't been sent here, so it can't be played yet. It was made before videos were stored in the cloud. Start over makes a new version you can watch here.";
  return `<p class="msg">${text}</p>`;
}

async function page(env: Env, id: string, msg: string): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return notFound("/episodes", "See all episodes");
  const base = `/episodes/${encodeURIComponent(e.id)}`;
  const src = (e.video_key ? await signedUrl(env, e.video_key) : "") || e.video_url;
  const video = src ? `<video controls playsinline preload="metadata" src="${esc(src)}"></video>` : noVideo(e);
  const show = await env.DB.prepare("SELECT name FROM shows WHERE slug = ?").bind(e.series).first<{ name: string }>();
  const pc = await pcStatus(env);
  const making = ["queued", "running", "waiting"].includes(e.status), actions = runActions(e, true);
  const body = `${video}<h1${src ? ' style="margin-top:18px"' : ""}>${esc(e.title || e.id)}</h1>
    <p>${chipOf(e, pc)} <small>${show ? `${esc(show.name)} · ` : ""}updated ${esc(when(e.updated_at))}, Dhaka time</small></p>
    ${e.status === "queued" ? "" : steps(e.stage)}${e.detail && e.status !== "awaiting_approval" ? `<p>${esc(plain(e.detail))}</p>` : ""}
    ${making ? `<div class="card"><p style="margin-top:0"><span class="live ${engineWords(pc).dot}"></span>${esc(engineWords(pc).text)}</p><p class="muted">You can close this page. The finished video appears on Home for you to watch.</p><a class="btn" href="${base}">Check again</a></div>` : ""}
    ${actions ? `<div class="decide">${actions}</div>` : ""}
    ${await shortsHtml(env, e.id)}
    <h2 id="comments">Comments</h2>${await commentsHtml(env, e.id, `${base}/comment`)}
    <h2>About this episode</h2>
    ${e.brief ? `<div class="card"><small>The idea${e.created_by ? `, from ${esc(e.created_by)}` : ""}</small><p class="pre">${esc(e.brief)}</p></div>` : ""}
    ${postTexts(e, base)}
    ${e.logic_report ? `<details><summary>Story check</summary><pre>${esc(e.logic_report)}</pre></details>` : ""}
    <details><summary>Technical log</summary><pre>${esc(e.log.split("\n").slice(-80).join("\n")) || "(empty)"}</pre></details>
    ${otherActions(e)}`;
  return frame(e.title || e.id, "/episodes", body, { msg, heading: false, back: show ? [`/projects/${e.series}`, show.name] : ["/library", "Library"] });
}

async function act(request: Request, env: Env, id: string, action: string, who = ""): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  const base = `/episodes/${encodeURIComponent(id)}`;
  const t = now();
  const by = nameOf(who);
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
  if (action === "cancel") {
    if (!parked(e)) return redirect(base, "It is being made right now, so it can't be cancelled. You can reject it when it is finished.");
    // the WHERE keeps an engine that picked it up a moment ago from being overruled
    const r = await env.DB.prepare("UPDATE episodes SET status = 'rejected', detail = 'Cancelled before it was finished.', rerun = 0, resume = 0, updated_at = ? WHERE id = ? AND status = ? AND updated_at = ?").bind(t, id, e.status, e.updated_at).run();
    if (!r.meta.changes) return redirect(base, "It just started, so it can't be cancelled now.");
    await record("reject", "rejected", "cancelled").run();
    return redirect(base, "Cancelled.");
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
    return redirect(base, `Continue asked. ${await engineNote(env)}`);
  }
  // rerun (Start over)
  await env.DB.batch([env.DB.prepare("UPDATE episodes SET rerun = 1, updated_at = ? WHERE id = ?").bind(t, id), record("edit", "rerun")]);
  return redirect(base, `Start over asked. ${await engineNote(env)}`);
}

/** Starts the cloud engine if it is connected, and says when the work just asked for will begin. */
export async function engineNote(env: Env): Promise<string> {
  const pc = await pcStatus(env);
  // a cloud run may be about to end, so it is asked again; only one copy runs at a time and nothing is done twice
  if (pc.online && !pc.cloud) return "It starts within a minute.";
  return (await startShowsEngine(env))?.message ?? "The cloud picks it up at its next check, usually within a few hours.";
}
