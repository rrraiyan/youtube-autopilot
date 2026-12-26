// The full log of a video: what every AI was asked, what it answered, how long it took, when another one took over and why.
// The engine sends the entries (src/autopilot/trace.py) with keys already taken out. Everyone who signs in can read them.
import { lasted } from "./activity";
import { aiName, aiTabs } from "./ais";
import { Env, now } from "./db";
import { when } from "./posts";
import { requireRunner } from "./runners";
import { count, esc, live, notFound, page } from "./ui";
import { plain } from "./words";

const KINDS = ["ai", "switch", "note", "work", "step"];
const REF = /^[est]:[A-Za-z0-9._-]{1,80}$/;
const LONG = 62_000, SHOWN = 600;
export const KEEP_DAYS = 90; // the long texts (question, answer, error) are cleared after this; the line itself stays
const LINE = "id, ref, at, kind, step, task, provider, model, was, seconds, ok, note, kept";

export interface LogRow { id: number; ref: string; at: string; kind: string; step: string; task: string; provider: string; model: string; was: string; seconds: number | null; ok: number | null; note: string; kept: number; error?: string; asked?: string; answered?: string }

const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json" } });

/** Engine side: POST /api/log {ref, entries}. An entry sent again (or finished after it was shown as running) replaces itself. */
export async function handleLogApi(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/log" || request.method !== "POST") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  let body: any;
  try { body = await request.json(); } catch { return json({ error: "body must be JSON" }, 400); }
  const ref = body?.ref, list = body?.entries;
  if (typeof ref !== "string" || !REF.test(ref) || !Array.isArray(list) || !list.length || list.length > 50) return json({ error: "bad log" }, 400);
  if (me.runner) {
    const id = ref.slice(2), theirs = ref[0] === "e" ? env.DB.prepare("SELECT 1 FROM episodes WHERE id = ?1 AND run_by = ?2") : ref[0] === "s" ? env.DB.prepare("SELECT 1 FROM shows WHERE slug = ?1 AND (run_by = ?2 OR ideas_by = ?2)") : null;
    if (!theirs || !(await theirs.bind(id, me.runner).first())) return json({ error: "someone else's work" }, 403);
  }
  const s = (v: unknown, n: number): string => (typeof v === "string" ? v.slice(0, n) : ""), sql = [];
  for (const e of list) {
    if (!e || typeof e !== "object" || !KINDS.includes(e.kind) || !/^[\w-]{8,64}$/.test(String(e.uid ?? "")) || Number.isNaN(Date.parse(e.at))) return json({ error: "bad entry" }, 400);
    sql.push(env.DB.prepare(`INSERT INTO ai_log (uid, ref, at, kind, step, task, provider, model, was, seconds, ok, note, error, asked, answered) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
      ON CONFLICT(uid) DO UPDATE SET seconds = excluded.seconds, ok = excluded.ok, error = excluded.error, asked = excluded.asked, answered = excluded.answered WHERE excluded.ok IS NOT NULL AND ai_log.ref = excluded.ref`)
      .bind(e.uid, ref, new Date(Date.parse(e.at)).toISOString(), e.kind, s(e.step, 200), s(e.task, 200), s(e.provider, 40), s(e.model, 100), s(e.was, 140),
        typeof e.seconds === "number" && Number.isFinite(e.seconds) ? e.seconds : null, typeof e.ok === "boolean" ? Number(e.ok) : null, s(e.note, 2000), s(e.error, 8000), s(e.asked, LONG), s(e.answered, LONG)));
  }
  sql.push(env.DB.prepare("UPDATE ai_log SET asked = '', answered = '', error = '', kept = 0 WHERE kept = 1 AND at < ?").bind(new Date(Date.now() - KEEP_DAYS * 86_400_000).toISOString()));
  await env.DB.batch(sql);
  return json({ ok: true });
}

const took = (s: number | null): string => s === null ? "" : s < 1 ? "under a second" : s < 90 ? `${Math.round(s)} s` : lasted(s * 1000);
const of = (r: LogRow): string => aiName(`${r.provider}:${r.model}`);
const clock = (at: string): string => new Date(Date.parse(at) + 6 * 3600_000).toISOString().slice(11, 16);
/** An AI that never reported back: its machine was stopped. Claude may take 15 minutes for one answer, so half an hour is surely lost. */
const lost = (r: LogRow): boolean => r.ok === null && Date.now() - Date.parse(r.at) > 30 * 60_000;

function words(r: LogRow): { title: string; line: string; state: string; mark: string } {
  if (r.kind === "switch") return { title: `${of(r)} took over`, line: `${aiName(r.was)} was doing "${r.task}", but ${r.note || "it failed"}.`, state: "Switched", mark: "switch" };
  if (r.kind === "note") return { title: plain(r.note), line: r.task, state: "", mark: r.ok === 0 ? "bad" : "" };
  const state = r.ok === 1 ? "Worked" : r.ok === 0 ? "Failed" : lost(r) ? "Never finished" : "Working now";
  return { title: r.task || "A step", line: `${r.kind === "work" ? "Ordinary code, no AI" : of(r)}${r.seconds === null ? "" : `, ${took(r.seconds)}`}`, state, mark: r.ok === 1 ? "ok" : r.ok === 0 || lost(r) ? "bad" : "now" };
}

function row(r: LogRow): string {
  if (r.kind === "step") return `<li class="head">${esc(r.task)}</li>`;
  const w = words(r);
  return `<li><a href="/log/entry/${r.id}"><time>${clock(r.at)}</time><span class="dot ${w.mark}"></span><span class="what"><b>${esc(w.title)}</b>${w.line ? `<small>${esc(w.line)}</small>` : ""}</span>${w.state && w.mark !== "ok" && w.mark !== "switch" ? `<em class="${w.mark}">${w.state}</em>` : ""}</a></li>`;
}
const rows = (list: LogRow[]): string => `<ol class="log">${list.map(row).join("")}</ol>`;

const fetchLog = async (env: Env, ref: string, n: number): Promise<LogRow[]> =>
  (await env.DB.prepare(`SELECT ${LINE} FROM ai_log WHERE ref = ? ORDER BY at DESC, id DESC LIMIT ?`).bind(ref, n).all<LogRow>()).results.reverse();

/** Who did how much, in one line for each AI. */
async function tally(env: Env, ref: string): Promise<string> {
  const list = (await env.DB.prepare("SELECT kind, provider, model, COUNT(*) AS n, SUM(ok = 0) AS bad, SUM(seconds) AS secs FROM ai_log WHERE ref = ? AND kind IN ('ai','switch') GROUP BY kind, provider, model ORDER BY n DESC").bind(ref).all<any>()).results;
  const ais = list.filter((r) => r.kind === "ai"), switches = list.filter((r) => r.kind === "switch").reduce((n, r) => n + r.n, 0);
  if (!ais.length) return "";
  return `<ul class="tally">${ais.map((r) => `<li><b>${esc(aiName(`${r.provider}:${r.model}`))}</b> ${count(r.n, "request")}, ${took(r.secs ?? 0)}${r.bad ? `, <span class="bad">${r.bad} failed</span>` : ""}</li>`).join("")}</ul>${switches ? `<p>Another AI had to take over ${switches === 1 ? "once" : `${switches} times`}.</p>` : ""}`;
}

/** The log on a video's own page: who did how much, the latest steps, and the way to all of them. */
export async function logPanel(env: Env, ref: string, making: boolean): Promise<string> {
  const [list, sum] = await Promise.all([fetchLog(env, ref, 7), tally(env, ref)]);
  const last = list.filter((r) => r.kind !== "step");
  if (!last.length && !making) return "";
  return `<h2 id="log">Who did what</h2>${live("ailog", last.length ? `<div class="card">${sum}<h3>Latest</h3>${rows(last)}<a class="btn" href="/log/${esc(ref)}">See every step</a></div>` : `<p class="muted">Nothing yet. Every step shows here as it happens, with the AI that did it.</p>`)}`;
}

/** The name and page of the work an entry belongs to, and whether it is still being made. */
async function workOf(env: Env, ref: string): Promise<{ title: string; href: string; busy: boolean } | null> {
  const id = ref.slice(2);
  if (ref[0] === "e") {
    const e = await env.DB.prepare("SELECT title, status FROM episodes WHERE id = ?").bind(id).first<any>();
    return e && { title: e.title || id, href: `/episodes/${encodeURIComponent(id)}`, busy: ["queued", "running", "waiting"].includes(e.status) };
  }
  if (ref[0] === "s") {
    const s = await env.DB.prepare("SELECT name, status, ideas_wanted FROM shows WHERE slug = ?").bind(id).first<any>();
    return s && { title: s.name, href: `/projects/${encodeURIComponent(id)}`, busy: ["queued", "building", "painting"].includes(s.status) || Boolean(s.ideas_wanted) };
  }
  const t = await env.DB.prepare("SELECT title, status FROM topics WHERE id = ?").bind(Number(id) || 0).first<any>();
  return t && { title: t.title, href: `/topics/${id}`, busy: t.status === "making" };
}

export async function handleLog(request: Request, env: Env): Promise<Response | null> {
  const path = decodeURIComponent(new URL(request.url).pathname);
  if (request.method !== "GET" || (path !== "/log" && !path.startsWith("/log/"))) return null;
  if (path === "/log") return recent(env);
  const one = /^\/log\/entry\/(\d+)$/.exec(path);
  if (one) return entry(env, Number(one[1]));
  const ref = path.slice(5), work = REF.test(ref) ? await workOf(env, ref) : null;
  if (!work) return notFound("/log", "See what the AIs did");
  const [list, sum] = await Promise.all([fetchLog(env, ref, SHOWN), tally(env, ref)]);
  return page("Every step", "/ais", `<p class="lead">${esc(work.title)}</p>${live("ailog", list.length ? `${sum ? `<div class="card">${sum}</div>` : ""}${list.length === SHOWN ? `<p class="muted">Only the latest ${SHOWN} steps are shown.</p>` : ""}<p class="muted">Tap a step to see what was asked and answered. Times are Dhaka time.</p><div class="card">${days(list)}</div>` : `<p class="muted">Nothing is logged for this one. Work done before this log existed has none.</p>`)}`,
    { poll: work.busy ? 8 : undefined, back: [work.href, "Back to it"] });
}

/** The steps with a heading for each day. */
function days(list: LogRow[]): string {
  const day = (r: LogRow) => new Date(Date.parse(r.at) + 6 * 3600_000).toISOString().slice(0, 10), out: string[] = [];
  let from = 0;
  for (let i = 1; i <= list.length; i++) if (i === list.length || day(list[i]) !== day(list[from])) {
    out.push(`<h3>${new Date(`${day(list[from])}T00:00:00Z`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" })}</h3>${rows(list.slice(from, i))}`);
    from = i;
  }
  return out.join("");
}

/** The latest of everything, one card for each video. */
async function recent(env: Env): Promise<Response> {
  const refs = (await env.DB.prepare("SELECT ref, MAX(at) AS at, SUM(kind = 'ai') AS n, SUM(kind = 'ai' AND ok = 0) AS bad, SUM(kind = 'switch') AS switched FROM (SELECT ref, at, kind, ok FROM ai_log ORDER BY at DESC LIMIT 3000) GROUP BY ref ORDER BY at DESC LIMIT 30").all<any>()).results;
  const cards = await Promise.all(refs.map(async (r) => {
    const w = await workOf(env, r.ref);
    return w ? `<div class="item"><div class="body"><a class="t" href="/log/${esc(r.ref)}">${esc(w.title)}</a><br><small>${{ e: "Episode", s: "Show", t: "Explainer" }[r.ref[0] as string]} · ${count(r.n, "AI request")}${r.bad ? `, ${r.bad} failed` : ""}${r.switched ? `, another AI took over ${r.switched === 1 ? "once" : `${r.switched} times`}` : ""}<br>Last step ${esc(when(r.at))}</small></div></div>` : "";
  }));
  return page("AIs", "/ais", `${aiTabs("/log")}<p class="lead">Every step of every video, and the AI that did it.</p>${live("recent", cards.join("") ? `<div class="list">${cards.join("")}</div>` : `<p class="muted">Nothing yet. The log starts with the next video that is made.</p>`)}`, { poll: 30 });
}

async function entry(env: Env, id: number): Promise<Response> {
  const r = await env.DB.prepare("SELECT * FROM ai_log WHERE id = ?").bind(id).first<LogRow>();
  const work = r && (await workOf(env, r.ref));
  if (!r || !work) return notFound("/log", "See what the AIs did");
  const w = words(r), near = await env.DB.batch<{ id: number }>([
    env.DB.prepare("SELECT id FROM ai_log WHERE ref = ?1 AND kind <> 'step' AND (at < ?2 OR (at = ?2 AND id < ?3)) ORDER BY at DESC, id DESC LIMIT 1").bind(r.ref, r.at, r.id),
    env.DB.prepare("SELECT id FROM ai_log WHERE ref = ?1 AND kind <> 'step' AND (at > ?2 OR (at = ?2 AND id > ?3)) ORDER BY at, id LIMIT 1").bind(r.ref, r.at, r.id)]);
  const [prev, next] = near.map((n) => n.results[0]?.id), box = (title: string, text = "") => (text ? `<h2>${title}</h2><pre class="full">${esc(pretty(text))}</pre>` : "");
  const gone = !r.kept ? `<p class="muted">The full text is kept for ${KEEP_DAYS} days, so it is gone for this step.</p>` : "";
  return page(w.title, "/ais", `<p><span class="chip ${w.mark === "bad" ? "failed" : w.mark === "now" ? "running" : ""}">${w.state || "Note"}</span></p>${w.line ? `<p>${esc(w.line)}</p>` : ""}
    <p class="muted">${esc(work.title)}, ${esc(when(r.at))}, Dhaka time${r.step ? `. Step: ${esc(r.step)}` : ""}</p>${gone}
    ${box(r.kind === "ai" && r.ok === 0 ? "What went wrong" : "Details", r.error)}${box("What it answered", r.answered)}${box("What it was asked", r.asked)}
    <div class="row">${prev ? `<a class="btn" href="/log/entry/${prev}">‹ Step before</a>` : ""}${next ? `<a class="btn" href="/log/entry/${next}">Step after ›</a>` : ""}</div>`,
    { poll: r.kind === "ai" && r.ok === null && !lost(r) ? 8 : undefined, back: [`/log/${r.ref}`, "Every step"] });
}

/** An answer in JSON is spread over lines, so a person can read it. */
function pretty(text: string): string {
  if (!/^\s*[[{]/.test(text)) return text;
  try { return JSON.stringify(JSON.parse(text), null, 2); } catch { return text; }
}
