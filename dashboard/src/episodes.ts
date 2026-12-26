// Sitcom episodes: owner pages under /episodes and engine API under /api/episodes.
// Added next to Raiyan's explainer pages; it reads and writes only the episodes table (plus a row in
// decisions when the owner approves or rejects), so nothing of the explainer side changes.
import { Activity, activityOf, answer, commentText, did, EPISODE_STEPS, isQuestion, lasted, noteStatement, panel, reached, roadCard, talk, Where } from "./activity";
import { Env, now } from "./db";
import { ON_YOUTUBE, schedule, slotNote, unschedule, when } from "./posts";
import { cloudFor, forRunner, requireRunner, runnerName, runnerOf, runnerWords } from "./runners";
import { shortsHtml } from "./shorts";
import { LATE, quiet, Signals, signals } from "./signal";
import { startShowsEngine } from "./github";
import { signedUrl } from "./store";
import { by as nameOf, count, esc, form, live, notFound, page as frame, redirect, thumb } from "./ui";
import { plain } from "./words";

export const STAGES = ["script", "logic", "voices", "render", "done"];
export const STATUSES = ["queued", "running", "waiting", "stopped", "failed", "awaiting_approval", "approved", "rejected"];
const LOG_KEEP = 20_000; // characters of log kept per episode
const ID = /^[A-Za-z0-9._-]{1,80}$/;

export interface EpisodeRow {
  id: string; brief?: string; created_by?: string; run_by?: string; series: string; title: string; episode_file: string; stage: string; status: string; detail: string;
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
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const id = m[1] ? decodeURIComponent(m[1]) : "";
  if (request.method === "GET" && !id) {
    const rows = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, brief, run_by, updated_at FROM episodes ORDER BY updated_at DESC").all();
    return json({ runner: me.runner, episodes: forRunner(rows.results, me.runner) });
  }
  if (!ID.test(id)) return json({ error: "bad episode id" }, 400);
  if (request.method === "GET") {
    const row = await env.DB.prepare("SELECT id, series, episode_file, stage, status, rerun, resume, brief, run_by, updated_at FROM episodes WHERE id = ?").bind(id).first();
    return row ? json(forRunner([row], me.runner)[0]) : json({ error: "not found" }, 404);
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
  if (old && (old.run_by ?? "") !== me.runner && me.runner) return json({ error: "someone else's episode" }, 403);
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
  if (!old || old.stage !== row.stage || old.status !== row.status) await noteStatement(env, `e:${id}`, "step", said(row), { author: cloudFor(me.runner), stage: row.stage, status: row.status, at: t }).run();
  if (!old && me.runner) await env.DB.prepare("UPDATE episodes SET run_by = ? WHERE id = ?").bind(me.runner, id).run();
  if (body.video_key) await env.DB.prepare("UPDATE episodes SET video_key = ? WHERE id = ?").bind(body.video_key, id).run();
  if (body.resume_taken === true) await env.DB.prepare("UPDATE episodes SET resume = 0 WHERE id = ?").bind(id).run();
  return json({ ok: true, status: row.status, rerun: row.rerun });
}

/** POST /api/engine: the engine says it is at work (every minute). */
export async function handleEngineStatus(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/engine") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  if (request.method !== "POST") return json({ error: "not found" }, 404);
  let body: any = {};
  try { body = await request.json(); } catch { /* empty is fine */ }
  if (Array.isArray(body?.usage) && body.usage.length) {
    const source = body.run ? `run:${String(body.run).slice(0, 20)}` : "shows", t = now();
    await env.DB.batch([
      env.DB.prepare("DELETE FROM allowance WHERE person = ? AND source LIKE 'run:%' AND updated_at < ?").bind(me.runner, new Date(Date.now() - 2 * 86_400_000).toISOString()),
      env.DB.prepare("INSERT INTO allowance (person, source, usage, updated_at) VALUES (?, ?, ?, ?) ON CONFLICT(person, source) DO UPDATE SET usage = excluded.usage, updated_at = excluded.updated_at")
        .bind(me.runner, source, JSON.stringify(body.usage.slice(0, 5)), t),
    ]);
  }
  if (me.runner || body?.run) return json({ ok: true }); // only the owner's shows cloud says whether it is at work
  await env.DB.prepare("INSERT INTO engine_status (id, seen_at, detail) VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE SET seen_at = excluded.seen_at, detail = excluded.detail")
    .bind(now(), String(body?.detail ?? "").slice(0, 200)).run();
  return json({ ok: true });
}

const SILENT_AFTER = 5 * 60_000;

/** `button`: the dashboard may start the cloud itself. Without that, the cloud still checks for work on its own timer. */
export interface EngineState { online: boolean; seen: string; cloud: boolean; button: boolean; state: "on" | "idle" | "soon" | "stuck"; signals: Signals }

/** Whether the engine is working. It only runs while there is work, so silence alone is not a problem. */
export async function pcStatus(env: Env): Promise<EngineState> {
  const heard = await signals(env), [st, work] = await env.DB.batch([
    env.DB.prepare("SELECT seen_at, detail FROM engine_status WHERE id = 1"),
    env.DB.prepare(`SELECT MIN(updated_at) AS since FROM (
      SELECT updated_at FROM episodes WHERE run_by = '' AND (status IN ('queued','running') OR rerun = 1 OR resume = 1)
      UNION ALL SELECT updated_at FROM shows WHERE run_by = '' AND (status IN ('queued','building')
        OR (status = 'painting' AND detail NOT LIKE 'Waiting for the free%')))`),
  ]);
  const last = st.results[0] as { seen_at: string; detail: string } | undefined;
  const button = heard.button;
  const base = { signals: heard, seen: last?.seen_at ?? "", cloud: last?.detail === "cloud", button };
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

/** What is left today of each person's free services: their shows and explainers added up, as counted by the engine. */
export async function budgetHtml(env: Env): Promise<string> {
  const [counts, connected] = await env.DB.batch([
    env.DB.prepare("SELECT person, usage FROM allowance ORDER BY updated_at"),
    env.DB.prepare("SELECT name FROM invites WHERE revoked = 0 AND engine_seen <> '' ORDER BY id"),
  ]);
  const rows = counts.results as { person: string; usage: string }[];
  if (!rows.length) return "";
  const people = ["", ...(connected.results as { name: string }[]).map((r) => `invite:${r.name}`)];
  return `<h2>Free allowance today</h2><p class="muted">Counted from the work done here, so it's an estimate.</p><div class="grid">${people.map((person) => {
    const sums = new Map<string, { used: number; limit: number; resets: number }>();
    for (const u of rows.filter((r) => r.person === person).flatMap((r) => JSON.parse(r.usage) as any[])) {
      const limit = Number(u?.limit), resets = Date.parse(u?.resets);
      if (!(limit > 0)) continue;
      const sum = sums.get(String(u.label)) ?? { used: 0, limit, resets: 0 };
      sum.limit = limit;
      if (resets > Date.now()) { sum.used += Math.max(0, Number(u.used) || 0); sum.resets = resets; } // else that day is over
      sums.set(String(u.label), sum);
    }
    const bars = [...sums].map(([label, { used, limit, resets }]) => {
      const back = resets ? ` · fresh at ${new Date(resets + 6 * 3600_000).toISOString().slice(11, 16)}` : "";
      return `<div><small>${esc(label.replace(/^./, (c) => c.toUpperCase()))}</small><br><b>${Math.max(0, limit - used)}</b> of about ${limit} left<br><meter min="0" max="${limit}" value="${Math.min(used, limit)}"></meter><br><small class="muted">${used} used${back}</small></div>`;
    }).join("");
    return `<div class="card"><h3>${esc(runnerName(person) || "Owner")}</h3>${bars ? `<div class="facts">${bars}</div>` : `<p class="muted">Nothing used yet.</p>`}</div>`;
  }).join("")}</div>`;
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

const DOING: Record<string, string> = { script: "The writers are working on the script.", logic: "The script is ready. Checking the story for holes.", voices: "The story holds up. Recording the voices.", render: "The voices are ready. Drawing the video." };
/** What the person needs to do, or what the engine said, in plain words. */
const reason = (e: EpisodeRow): string => plain(e.detail);

/** One sentence for the conversation each time an episode moves. */
function said(e: EpisodeRow): string {
  if (e.status === "running") return DOING[e.stage] ?? "Finishing up.";
  if (e.status === "waiting") return `Paused. ${reason(e)}`;
  if (e.status === "stopped") return `Stopped. ${reason(e)}`;
  if (e.status === "failed") return `Something went wrong. ${reason(e)}`;
  if (e.status === "awaiting_approval") return "It's ready to watch.";
  return e.status === "queued" ? "In line." : `${STATUS_WORDS[e.status] ?? e.status}.`;
}

/** Where an episode is on its road. Null for one that was closed before it was finished. */
export function whereIs(e: EpisodeRow, pc?: EngineState): Where | null {
  const steps = EPISODE_STEPS;
  if (e.stage === "done") return { steps, at: 5, mood: "done", now: e.status === "awaiting_approval" ? "Ready for you to watch." : `${STATUS_WORDS[e.status] ?? e.status}.` };
  if (["approved", "rejected"].includes(e.status)) return null;
  const silent = pc && quiet(e, pc.signals);
  if (e.status === "queued") return silent ? { steps, at: 0, mood: "stop", now: silent.text } : { steps, at: 0, mood: "wait", now: e.run_by ? `In line for ${runnerName(e.run_by)}'s own keys.` : pc?.online ? "In line. The cloud is working and gets to it next." : "In line. The cloud hasn't started on it yet." };
  const at = 1 + Math.max(0, STAGES.indexOf(e.stage)), m = /scene (\d+) of (\d+)/i.exec(e.detail), part = m ? (Number(m[1]) - 1) / Math.max(1, Number(m[2])) : 0;
  const words = reason(e), dull = !words || /^(Starting\.|Picked up by)/.test(words);
  if (silent) return { steps, at, part, mood: "stop", now: silent.text };
  return { steps, at, part, mood: e.status === "running" ? (!e.run_by && pc && !pc.online ? "wait" : "go") : e.status === "waiting" ? "wait" : "stop", now: e.status === "running" && dull ? DOING[e.stage] ?? "Being made." : words };
}

/** How things stand, as an answer to a comment. `since`: when this step began. */
async function standing(env: Env, e: EpisodeRow, pc: EngineState, since = ""): Promise<string> {
  const w = whereIs(e, pc), long = since ? ` It has been on this step for ${lasted(Date.now() - Date.parse(since))}.` : "";
  if (e.status === "queued") return `It's in line and hasn't been started. ${await runnerWords(env, e.run_by ?? "") ?? engineWords(pc).text}`;
  if (e.status === "running" && w) return `It's on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}${long} I can't say exactly when it will be ready.`;
  if (e.status === "waiting" && w) return `It's paused on step ${w.at + 1} of ${w.steps.length}, ${w.steps[w.at].name.toLowerCase()}. ${w.now}`;
  if (["stopped", "failed"].includes(e.status)) return e.resume ? "It had stopped. Continue is asked, so the cloud takes it up again at its next run." : `It has stopped and needs you. ${reason(e)} Continue carries on from where it stopped.`;
  if (e.status === "awaiting_approval") return "It's ready. Watch it at the top of this page, then approve or reject it.";
  if (e.status === "approved") {
    const p = await env.DB.prepare("SELECT slot_at, status FROM posts WHERE episode = ? AND n = 0").bind(e.id).first<{ slot_at: string; status: string }>();
    return `It's approved. ${!p ? "It has no posting time yet." : p.status === "failed" ? "Posting it failed. The Schedule page says why." : p.status === "uploaded" && p.slot_at <= now() ? "It's on YouTube." : `Its posting time is ${when(p.slot_at)}.`}`;
  }
  return "This episode is closed.";
}

const stopOf = (a: Activity): number => a.status === "queued" ? 0 : a.stage === "done" ? 5 : 1 + STAGES.indexOf(a.stage);

const chipOf = (e: EpisodeRow, pc?: EngineState): string => {
  const silent = pc && quiet(e, pc.signals);
  return silent ? `<span class="chip stopped">${silent.chip}</span>` : `<span class="chip ${esc(e.status)}">${esc(STATUS_WORDS[e.status] ?? e.status)}</span>`;
};

/** The road on a card, while there is something to follow. */
function onRoad(e: EpisodeRow, pc?: EngineState): string {
  const w = e.stage === "done" ? null : whereIs(e, pc);
  return w ? roadCard(w) : e.status === "awaiting_approval" ? "" : `<p class="muted">${esc(plain(e.detail))}</p>`;
}

/** One run as a card, with its picture, steps and buttons. */
export function runCard(e: EpisodeRow, pc?: EngineState, extra = ""): string {
  const href = `/episodes/${encodeURIComponent(e.id)}`;
  return `<div class="card vid">${e.stage === "done" ? thumb(href, artOf(e.series, e.art, e.id), `Open ${e.title || e.id}`, true) : ""}<div class="in"><h3><a href="${href}">${esc(e.title || e.id)}</a></h3>
    ${e.show_name ? `<small>${esc(e.show_name)}</small>` : ""}<p style="margin:6px 0">${chipOf(e, pc)}</p>${onRoad(e, pc)}${extra}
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
  return frame("Episodes", "/episodes", (rows.length ? `<div class="grid">${rows.map((e) => runCard(e, pc)).join("")}</div>` : `<p class="muted">No episodes yet. <a href="/new">Create the first one</a>.</p>`), { msg });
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
  const [rows, older] = await Promise.all([activityOf(env, `e:${id}`),
    env.DB.prepare("SELECT author, text, created_at FROM episode_comments WHERE episode = ? ORDER BY id").bind(id).all<{ author: string; text: string; created_at: string }>()]);
  const w = whereIs(e, pc), making = ["queued", "running", "waiting"].includes(e.status), actions = runActions(e, true), shorts = await shortsHtml(env, e.id);
  const theirs = await runnerWords(env, e.run_by ?? "");
  const cloud = theirs ? `<p>${esc(theirs)} <a href="/team">Team</a></p>${pc.button && e.status === "queued" && quiet(e, pc.signals)?.chip === "No signal" ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}` : `<p><span class="live ${engineWords(pc).dot}"></span>${esc(engineWords(pc).text)}</p>${pc.button && !pc.online ? `<div class="row">${form("/engine/start", "Start the cloud now")}</div>` : ""}<p class="muted">You can close this page. The finished video appears on Home.</p>`;
  const conversation = talk(rows, `${base}/comment`, { older: older.results, hint: "Comments shape the next ideas for this show. Before the writers start, they are added to this episode's idea too." });
  const body = `${live("player", video, e.video_key || e.video_url || e.stage)}
    ${live("head", `<h1${src ? ' style="margin-top:18px"' : ""}>${esc(e.title || e.id)}</h1><p>${chipOf(e, pc)} <small>${show ? `${esc(show.name)} · ` : ""}updated ${esc(when(e.updated_at))}, Dhaka time</small></p>`)}
    ${live("where", w && e.stage !== "done" ? panel(w, reached(rows, e.created_at, stopOf), making ? cloud : "") : w ? "" : `<p>${esc(plain(e.detail))}</p>`)}
    ${live("decide", actions ? `<div class="decide">${actions}</div>` : "")}
    ${making ? conversation : ""}
    ${live("shorts-box", shorts, `${shorts.length}`)}
    ${making ? "" : conversation}
    <h2>About this episode</h2>
    ${e.brief ? `<div class="card"><small>The idea${e.created_by ? `, from ${esc(e.created_by)}` : ""}</small>${live("idea", `<p class="pre">${esc(e.brief)}</p>`)}</div>` : ""}
    ${postTexts(e, base)}
    ${e.logic_report ? `<details><summary>Story check</summary><pre>${esc(e.logic_report)}</pre></details>` : ""}
    <details><summary>Technical log</summary>${live("log", `<pre>${esc(e.log.split("\n").slice(-80).join("\n")) || "(empty)"}</pre>`)}</details>
    ${live("other", otherActions(e))}`;
  return frame(e.title || e.id, "/episodes", body, { msg, heading: false, poll: making || e.resume || e.rerun ? 8 : undefined, back: show ? [`/projects/${e.series}`, show.name] : ["/library", "Library"] });
}

async function act(request: Request, env: Env, id: string, action: string, who = ""): Promise<Response> {
  const e = await env.DB.prepare("SELECT * FROM episodes WHERE id = ?").bind(id).first<EpisodeRow>();
  if (!e) return redirect("/episodes", "That episode is not here.");
  const base = `/episodes/${encodeURIComponent(id)}`;
  const t = now();
  const by = nameOf(who);
  const tell = (text: string) => did(env, `e:${id}`, who, text, { stage: e.stage, status: "owner", at: t });
  const record = (act: string, after: string, note = "") =>
    env.DB.prepare("INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES ('episode', ?, ?, ?, ?, ?, ?)")
      .bind(id, act, e.status, after, note ? `${by}: ${note}` : `by ${by}`, t);
  if (action === "comment") {
    const text = await commentText(request);
    if (!text) return redirect(base, "Write something first.");
    await env.DB.prepare("INSERT INTO episode_comments (episode, author, text, created_at) VALUES (?, ?, ?, ?)").bind(id, by, text, t).run();
    // an episode nobody has started can still take the comment in: the writers read the idea when they begin
    let kept = "Noted. It shapes the next ideas for this show. It doesn't change this episode.";
    if (e.status === "queued" && e.brief && !isQuestion(text)) {
      const r = await env.DB.prepare("UPDATE episodes SET brief = substr(brief || ?, 1, 4000) WHERE id = ? AND status = 'queued'").bind(`\n\nAlso, from ${by}: ${text}`, id).run();
      if (r.meta.changes) kept = "Added to the idea, so the writers will see it.";
    }
    const steps = reached(await activityOf(env, `e:${id}`), e.created_at, stopOf), pc = await pcStatus(env), w = whereIs(e, pc);
    const after = new Date(Date.parse(t) + 1).toISOString();
    await noteStatement(env, `e:${id}`, "reply", answer(await standing(env, e, pc, w ? steps.get(w.at) : ""), text, kept), { at: after }).run();
    return redirect(base, "Comment added.", "#comments");
  }
  if (action === "approve" || action === "reject") {
    const status = action === "approve" ? "approved" : "rejected";
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET status = ?, updated_at = ? WHERE id = ?").bind(status, t, id), record(action, status), tell(status === "approved" ? "Approved." : "Rejected."),
      // a finished episode changes what should come next: ask for fresh ideas for its show
      env.DB.prepare("UPDATE shows SET ideas_wanted = 1, ideas_by = ? WHERE slug = ?").bind(runnerOf(who), e.series)]);
    if (action === "approve") return redirect(base, `Approved.${slotNote(await schedule(env, e.series, id, 0))}`);
    return redirect(base, `Rejected.${(await unschedule(env, id, 0)) ? "" : ON_YOUTUBE}`);
  }
  if (action === "cancel") {
    if (!parked(e)) return redirect(base, "It is being made right now, so it can't be cancelled. You can reject it when it is finished.");
    // the WHERE keeps an engine that picked it up a moment ago from being overruled
    const r = await env.DB.prepare("UPDATE episodes SET status = 'rejected', detail = 'Cancelled before it was finished.', rerun = 0, resume = 0, updated_at = ? WHERE id = ? AND status = ? AND updated_at = ?").bind(t, id, e.status, e.updated_at).run();
    if (!r.meta.changes) return redirect(base, "It just started, so it can't be cancelled now.");
    await env.DB.batch([record("reject", "rejected", "cancelled"), tell("Cancelled.")]);
    return redirect(base, "Cancelled.");
  }
  if (action === "texts") {
    let f = new FormData();
    try { f = await request.formData(); } catch { /* handled below */ }
    const get = (k: string, n: number) => String(f.get(k) ?? "").trim().slice(0, n);
    if (!get("title", 100)) return redirect(base, "The episode needs a title.");
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET post_title = ?, post_description = ?, post_tags = ?, updated_at = ? WHERE id = ?")
      .bind(get("title", 100), get("description", 4000), get("tags", 300).replace(/[#<>,]/g, " ").replace(/\s+/g, " ").trim(), t, id), record("edit", "texts"), tell("Changed the title or description.")]);
    return redirect(base, "Saved.");
  }
  if (action === "note") {
    let note = "";
    try {
      note = String((await request.formData()).get("note") ?? "").slice(0, 4000);
    } catch { /* empty note */ }
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET note = ?, updated_at = ? WHERE id = ?").bind(note, t, id), record("note", "", note), tell("Changed the note.")]);
    return redirect(base, "Note saved.");
  }
  if (action === "continue") {
    if (!["stopped", "failed"].includes(e.status)) return redirect(base, "It is not stopped, so there is nothing to continue.");
    await env.DB.batch([env.DB.prepare("UPDATE episodes SET resume = 1, run_by = ?, updated_at = ? WHERE id = ?").bind(runnerOf(who), t, id), record("edit", "continue"), tell("Asked it to continue.")]);
    return redirect(base, `Continue asked. ${await engineNote(env, who)}`);
  }
  // rerun (Start over)
  await env.DB.batch([env.DB.prepare("UPDATE episodes SET rerun = 1, run_by = ?, updated_at = ? WHERE id = ?").bind(runnerOf(who), t, id), record("edit", "rerun"), tell("Asked for a new version.")]);
  return redirect(base, `Start over asked. ${await engineNote(env, who)}`);
}

/** Starts the cloud engine if it is connected, and says when the work just asked for will begin. */
export async function engineNote(env: Env, who = ""): Promise<string> {
  const theirs = await runnerWords(env, runnerOf(who)), pc = await pcStatus(env);
  // a cloud run may be about to end, so it is asked again; only one copy per person runs at a time and nothing is done twice
  if (!theirs && pc.online && !pc.cloud) return "It starts within a minute.";
  const started = (await startShowsEngine(env))?.message ?? "The cloud picks it up at its next check, usually within a few hours.";
  return theirs ? `${started} ${theirs}` : started;
}
