// What is happening to one piece of work, in front of the person: the road it travels with a rickshaw at the current stop,
// what each step means and how long it took, and a conversation where every note gets a short automatic answer.
// The answers are filled-in sentences about the real state, not AI.
import { Env, now } from "./db";
import { when } from "./posts";
import { emblem } from "./theme";
import { by, esc, live } from "./ui";

export interface Step { name: string; doing: string }
export interface Activity { id: number; ref: string; kind: string; author: string; stage: string; status: string; text: string; created_at: string }

/** `at`: the stop it is at; `part`: how far into it (0 to 1). `mood` sets how the rickshaw looks. */
export interface Where { steps: Step[]; at: number; part?: number; mood: "go" | "wait" | "stop" | "done"; now: string }

export const EPISODE_STEPS: Step[] = [
  { name: "Sent", doing: "Your idea is saved" }, { name: "Script", doing: "The script is written and judged" }, { name: "Check", doing: "The story is checked for holes and fixed" },
  { name: "Voices", doing: "Every line is recorded" }, { name: "Drawing", doing: "Every scene is drawn, then the Shorts are cut" }, { name: "Watch", doing: "Ready for you to watch and approve" }];
export const SHOW_STEPS: Step[] = [
  { name: "Sent", doing: "Your show is saved" }, { name: "Writing", doing: "The rules, cast and places are written" }, { name: "Painting", doing: "Every character and place is painted" }, { name: "Ready", doing: "Ready for its first episode" }];
export const EXPLAINER_STEPS: Step[] = [
  { name: "Sent", doing: "Your topic is saved" }, { name: "Research", doing: "Sources are found and read" }, { name: "Script", doing: "The script is written and every claim checked" },
  { name: "Pictures", doing: "A picture is planned for every phrase" }, { name: "Video", doing: "The voice, reels and long video are made" }, { name: "Watch", doing: "Ready for you to watch and approve" }];

const wheel = (x: number) => `<circle cx="${x}" cy="35" r="9" fill="none" stroke="#17130c" stroke-width="3"/><path class="spin" d="M${x} 27v16M${x - 8} 35h16" stroke="#17130c" stroke-width="1.6"/>`;
const RICKSHAW = `<svg viewBox="0 0 70 46" aria-hidden="true"><path d="M31 28V13Q31 3 20 3H9Q4 3 5 9L8 28z" fill="#e0246e" stroke="#17130c" stroke-width="2"/><path d="M8 14Q18 20 31 13" fill="none" stroke="#ffc21a" stroke-width="3"/><circle cx="19" cy="10" r="3" fill="#fff3c4"/><path d="M5 27h29l3 4H8z" fill="#1558c0" stroke="#17130c" stroke-width="2"/><path d="M35 30l9-11h9l5 15M44 19l4 13H34" fill="none" stroke="#17130c" stroke-width="2.5" stroke-linejoin="round"/><path d="M42 17h7M50 15l5-1" stroke="#17130c" stroke-width="3" stroke-linecap="round"/>${wheel(17)}${wheel(58)}</svg>`;

/** The road, small enough for a card. The words under it say the same, so screen readers skip the picture. */
export function road(w: Where): string {
  const last = w.steps.length - 1, pos = Math.min(100, ((w.at + (w.at < last ? Math.min(0.9, w.part ?? 0) : 0)) / last) * 100).toFixed(1);
  return `<div class="road ${w.mood}" aria-hidden="true"><div class="lane"><i style="width:${pos}%"></i>${w.steps.map((_, i) => `<b class="${i < w.at || w.mood === "done" ? "past" : i === w.at ? "now" : ""}" style="left:${((i / last) * 100).toFixed(1)}%"></b>`).join("")}<span class="rick" style="left:${pos}%">${RICKSHAW}</span></div>
    <ol>${w.steps.map((s, i) => `<li${i === w.at ? ' class="now"' : ""} style="left:${((i / last) * 100).toFixed(1)}%">${s.name}</li>`).join("")}</ol></div>`;
}

/** The road with one line of words, for cards. */
export const roadCard = (w: Where): string => `${road(w)}<p class="stepline">${w.mood === "done" ? "" : `Step ${w.at + 1} of ${w.steps.length}. `}${esc(w.now)}</p>`;

export function lasted(ms: number): string {
  const m = Math.round(ms / 60_000);
  if (m < 1) return "less than a minute";
  if (m < 60) return `${m} minute${m === 1 ? "" : "s"}`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} hour${h === 1 ? "" : "s"}${m % 60 ? ` ${m % 60} min` : ""}` : `${Math.floor(h / 24)} days`;
}

/** When each stop was first reached. `stops` turns a stored step into its place on the road. */
export function reached(rows: Activity[], sent: string, stops: (a: Activity) => number): Map<number, string> {
  const at = new Map<number, string>([[0, sent]]);
  for (const r of rows) if (r.kind === "step") { const n = stops(r); if (n > 0 && !at.has(n)) at.set(n, r.created_at); }
  return at;
}

/** The big panel at the top of a page: road, what is happening now, and the list of steps with their times. */
export function panel(w: Where, times: Map<number, string>, extra = ""): string {
  const t = (n: number) => { for (let i = n; i < w.steps.length; i++) if (times.has(i)) return Date.parse(times.get(i)!); return NaN; };
  const rows = w.steps.map((s, i) => {
    const state = i < w.at || w.mood === "done" ? "past" : i === w.at ? "now" : "", from = times.has(i) ? Date.parse(times.get(i)!) : NaN;
    const to = state === "past" ? t(i + 1) : Date.now(), took = i === 0 || Number.isNaN(from) || Number.isNaN(to) || i === w.steps.length - 1 ? "" : state === "past" ? `took ${lasted(to - from)}` : state === "now" ? `${lasted(to - from)} so far` : "";
    return `<li class="${state}"><span class="dot"></span><div><b>${s.name}</b>${state === "past" ? ' <span class="sr">done</span>' : ""}${took ? ` <small>${took}</small>` : ""}<br><small>${s.doing}</small></div></li>`;
  }).join("");
  return `<section class="card track ${w.mood}">${road(w)}<p class="nowline" aria-live="polite">${esc(w.now)}</p>${extra}<details${w.mood === "done" ? "" : " open"}><summary>All the steps</summary><ol class="stops">${rows}</ol></details><p class="tick" hidden><span class="live on"></span><span>This page updates by itself</span></p></section>`;
}

// ---------- the conversation ----------

export const noteStatement = (env: Env, ref: string, kind: "step" | "comment" | "reply", text: string, o: { author?: string; stage?: string; status?: string; at?: string } = {}) =>
  env.DB.prepare("INSERT INTO activity (ref, kind, author, stage, status, text, created_at) VALUES (?,?,?,?,?,?,?)")
    .bind(ref, kind, o.author ?? "", o.stage ?? "", o.status ?? "", text.slice(0, 2000), o.at ?? now());

/** Something a person did, under their name. Every such action goes through here, so the Activity page misses none. */
export const did = (env: Env, ref: string, who: string, text: string, o: { stage?: string; status?: string; at?: string } = {}) =>
  noteStatement(env, ref, "step", text, { ...o, author: by(who) });

export const activityOf = async (env: Env, ref: string): Promise<Activity[]> =>
  (await env.DB.prepare("SELECT * FROM (SELECT * FROM activity WHERE ref = ? ORDER BY id DESC LIMIT 200) ORDER BY id").bind(ref).all<Activity>()).results;

const QUESTION = /[?？]|^\s*(what|when|where|why|who|how|is|are|can|could|will|does|do|did|has|status|update|any news|কখন|কবে|কেন|কি|কী|কোথায়|কত)(\s|$)/i;
export const isQuestion = (text: string): boolean => QUESTION.test(text);

/** The automatic answer: how things stand, then what became of the note. */
export const answer = (status: string, text: string, kept: string): string => (isQuestion(text) ? status : `${kept} ${status}`).trim();

/** The conversation: steps, notes and answers in order, and the box to write in. Older episode comments live in their own table. */
export function talk(rows: Activity[], action: string, o: { older?: { author: string; text: string; created_at: string }[]; hint: string }): string {
  const all = [...rows, ...(o.older ?? []).map((c) => ({ ...c, kind: "comment" }))].map((x, i) => ({ x, i })).sort((a, b) => a.x.created_at.localeCompare(b.x.created_at) || a.i - b.i).map(({ x }) => x);
  const one = (r: { kind: string; author: string; text: string; created_at: string }) => {
    const time = `<small>${esc(when(r.created_at))}</small>`;
    return r.kind === "comment" ? `<div class="say me"><p>${esc(r.text)}</p><small>${esc(r.author)} · </small>${time}</div>`
      : `<div class="say${r.kind === "step" ? " step" : ""}">${r.kind === "reply" ? emblem(26) : ""}<div><p>${esc(r.text)}</p>${r.kind === "reply" ? "<small>Automatic answer · </small>" : r.author ? `<small>${esc(r.author)} · </small>` : ""}${time}</div></div>`;
  };
  const old = all.slice(0, -12), fresh = all.slice(-12);
  return `<h2 id="comments">What's happening</h2><div class="card talk">${live("talk", `${old.length ? `<details><summary>Earlier (${old.length})</summary>${old.map(one).join("")}</details>` : ""}${fresh.map(one).join("") || `<p class="muted">Nothing yet. Each step shows up here as it happens.</p>`}`)}
    <form method="post" action="${esc(action)}" data-stay><label class="sr" for="say">Your comment</label><textarea id="say" name="text" required maxlength="2000" rows="2" placeholder="Ask how it's going, or leave a comment"></textarea><button class="main">Send</button></form><p class="muted"><small>${esc(o.hint)}</small></p></div>`;
}

export async function commentText(request: Request): Promise<string> {
  try { return String((await request.formData()).get("text") ?? "").trim().slice(0, 2000); } catch { return ""; }
}
