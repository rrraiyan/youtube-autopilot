// The AIs page: which AI does each step, one dropdown per step. A choice belongs to the person who makes it and counts for
// the work they start, so nobody's Claude is used for someone else. The lists match src/autopilot/choices.py in the engine.
import { Env, now } from "./db";
import { requireRunner, runnerOf } from "./runners";
import { when } from "./posts";
import { esc, page, redirect } from "./ui";

export const AI_NAMES: Record<string, string> = {
  "claude:opus": "Claude Opus", "claude:sonnet": "Claude Sonnet", "claude:haiku": "Claude Haiku",
  "gemini:gemini-helium": "Gemini Helium", "gemini:gemini-4-hydrogen": "Gemini 4 Hydrogen", "gemini:gemini-3.8-flash": "Gemini 3.8 Flash",
  "gemini:gemini-3.6-flash": "Gemini 3.6 Flash", "gemini:gemini-3-flash-preview": "Gemini 3 Flash", "gemini:gemini-3.5-flash-lite": "Gemini 3.5 Flash Lite",
  "gemini:gemini-3.1-flash-lite": "Gemini 3.1 Flash Lite", "gemini:gemini-flash-lite-latest": "Gemini Flash Lite", "gemini:gemini-decision-2": "Gemini Decision 2",
  "gemini:gemini-3.8-flash-tts": "Gemini 3.8 Flash voice", "gemini:gemini-3.8-flash-lite-tts": "Gemini 3.8 Flash Lite voice",
  "openrouter:z-ai/glm-5.3:free": "GLM 5.3", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free": "Nemotron 3 Ultra",
  "openrouter:nvidia/nemotron-3.5-super-vl:free": "Nemotron 3.5 Super VL", "openrouter:google/gemma-4-31b-it:free": "Gemma 4 31B",
  "groq:openai/gpt-oss-120b": "GPT-OSS 120B on Groq", "groq:whisper-large-v3-turbo": "Whisper on Groq",
  "cloudflare:flux-1-schnell": "FLUX.1 schnell", "cloudflare:flux-2-klein-4b": "FLUX.2 klein",
};
export const aiName = (ai: string): string => AI_NAMES[ai] ?? (ai.replace(/^[^:]*:/, "").replace(/:free$/, "") || "an AI");

const CLAUDE = ["claude:opus", "claude:sonnet", "claude:haiku"], LITE = "gemini:gemini-3.5-flash-lite";
const TEXT = [...CLAUDE, "gemini:gemini-helium", "gemini:gemini-4-hydrogen", "gemini:gemini-3.8-flash", "gemini:gemini-3.6-flash", "openrouter:z-ai/glm-5.3:free", "openrouter:nvidia/nemotron-3-ultra-550b-a55b:free"];
const VOICES = ["gemini:gemini-3.8-flash-tts", "gemini:gemini-3.8-flash-lite-tts"];

/** `usual` is today's setup. A step without `options` has one free AI that can do it, so there is nothing to pick. */
interface Job { id: string; name: string; does: string; usual: string; options?: string[] }
const story = (id: string, name: string, does: string): Job => ({ id, name, does, usual: "claude:opus", options: TEXT });
export const SHOW_JOBS: Job[] = [
  story("show.write", "Write the script", "Turns your idea into the episode, and rewrites it when the judges want changes."),
  story("show.judge", "Judge the script", "Scores it for humour, plot, language and safety."),
  story("show.check", "Check the story", "Finds holes in the story and fixes them."),
  story("show.direct", "Direct the lines", "Decides how each line is spoken and acted."),
  { id: "show.voice", name: "Speak the lines", does: "Records every character.", usual: VOICES[0], options: VOICES },
  { id: "show.listen", name: "Listen to the recordings", does: "Hears where each line starts, and catches words that aren't in the script.", usual: "gemini:gemini-3.6-flash", options: ["gemini:gemini-3.6-flash", "gemini:gemini-helium", "gemini:gemini-4-hydrogen", LITE] },
  story("show.shorts", "Pick the Shorts", "Chooses the best moments and writes their titles."),
  story("show.ideas", "Suggest episode ideas", "Reads the show so far and your comments."),
  story("show.create", "Create a new show", "Writes the rules, cast and places."),
  { id: "", name: "Paint characters and places", does: "Only one free AI here can keep a face the same from picture to picture.", usual: "cloudflare:flux-2-klein-4b" }];
export const EXPLAINER_JOBS: Job[] = [
  { id: "explainer.write", name: "Write the script", does: "Plans and writes the long video and its reels.", usual: "gemini:gemini-helium", options: TEXT },
  { id: "explainer.check", name: "Research and check facts", does: "Plans the research and checks every claim.", usual: LITE, options: [...TEXT, LITE] },
  { id: "explainer.pictures", name: "Choose pictures", does: "Looks at every picture and turns down the wrong ones.", usual: LITE, options: [LITE, "gemini:gemini-decision-2", "openrouter:nvidia/nemotron-3.5-super-vl:free", "openrouter:google/gemma-4-31b-it:free"] },
  { id: "explainer.voice", name: "Speak the script", does: "One voice reads the whole video.", usual: VOICES[0], options: VOICES },
  { id: "", name: "Draw missing pictures", does: "Used when no real photo fits.", usual: "cloudflare:flux-1-schnell" }];
const JOBS = [...SHOW_JOBS, ...EXPLAINER_JOBS].filter((j) => j.options);

const chosen = async (env: Env, person: string): Promise<Map<string, { ai: string; changed_at: string }>> =>
  new Map((await env.DB.prepare("SELECT job, ai, changed_at FROM ai_choices WHERE person = ?").bind(person).all<{ job: string; ai: string; changed_at: string }>()).results.map((r) => [r.job, r]));

/** The engine asks for the choices of the person it works for. */
export async function handleChoicesApi(request: Request, env: Env): Promise<Response | null> {
  if (new URL(request.url).pathname !== "/api/ais" || request.method !== "GET") return null;
  const me = await requireRunner(request, env);
  if (me instanceof Response) return me;
  const choices = Object.fromEntries([...(await chosen(env, me.runner))].map(([job, r]) => [job, r.ai]));
  return new Response(JSON.stringify({ choices }), { headers: { "content-type": "application/json" } });
}

export const aiTabs = (path: string): string =>
  `<div class="scroll">${[["/ais", "Choose the AIs"], ["/log", "What they did"]].map(([h, l]) => `<a class="pill${h === path ? " on" : ""}" href="${h}">${l}</a>`).join("")}</div>`;

function field(j: Job, now: string): string {
  if (!j.options) return `<div class="ai"><b>${esc(j.name)}</b><small>${esc(j.does)}</small><p>${esc(aiName(j.usual))}</p></div>`;
  const others = j.options.filter((a) => a !== j.usual), opt = (a: string) => `<option value="${esc(a)}"${a === now ? " selected" : ""}>${esc(aiName(a))}</option>`;
  const group = (label: string, list: string[]) => (list.length ? `<optgroup label="${label}">${list.map(opt).join("")}</optgroup>` : "");
  return `<label class="ai"><b>${esc(j.name)}</b><small>${esc(j.does)}</small><select name="${j.id}"><option value="">${esc(aiName(j.usual))} (usual)</option>${group("Your Claude plan", others.filter((a) => CLAUDE.includes(a)))}${group("Free", others.filter((a) => !CLAUDE.includes(a)))}</select></label>`;
}

export async function handleAis(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  if (url.pathname !== "/ais") return null;
  const person = runnerOf(who), jobs = person ? SHOW_JOBS : [...SHOW_JOBS, ...EXPLAINER_JOBS];
  if (request.method === "POST") {
    let f: FormData;
    try { f = await request.formData(); } catch { return redirect("/ais", "That did not send. Try again."); }
    const t = now(), sql = [], old = await chosen(env, person);
    for (const j of JOBS) {
      if (!f.has(j.id) || !jobs.includes(j)) continue;
      const ai = String(f.get(j.id));
      if (ai && !j.options!.includes(ai)) return redirect("/ais", `Not saved: that AI can't do "${j.name}".`);
      if (ai === (old.get(j.id)?.ai ?? "")) continue;
      sql.push(!ai || ai === j.usual ? env.DB.prepare("DELETE FROM ai_choices WHERE person = ? AND job = ?").bind(person, j.id)
        : env.DB.prepare("INSERT INTO ai_choices (person, job, ai, changed_at) VALUES (?,?,?,?) ON CONFLICT(person, job) DO UPDATE SET ai = excluded.ai, changed_at = excluded.changed_at").bind(person, j.id, ai, t));
    }
    if (sql.length) await env.DB.batch(sql);
    return redirect("/ais", sql.length ? "Saved. It counts from the next step that starts." : "Nothing changed.");
  }
  const mine = await chosen(env, person), last = [...mine.values()].map((r) => r.changed_at).sort().at(-1);
  const list = (rows: Job[]) => `<div class="card ais">${rows.map((j) => field(j, mine.get(j.id)?.ai ?? "")).join("")}</div>`;
  return page("AIs", "/ais", `${aiTabs("/ais")}<p class="lead">Pick which AI does each step of the work you start. If it fails or runs out, the next one takes over and the log says why.</p>
    <form method="post" action="/ais"><h2>Shows</h2>${list(SHOW_JOBS)}
    ${person ? `<h2>Explainers</h2><p class="muted">Explainers run on the owner's setup, with the free AIs.</p>` : `<h2>Explainers</h2>${list(EXPLAINER_JOBS)}<p class="muted">Claude is used only for explainers you ask for yourself. For anyone else's, a free AI does the step.</p>`}
    <button class="big">Save</button></form>
    <p class="muted"><small>Claude always runs on the plan of the person who started the work. The free AIs have daily limits, and their makers may use what they are sent to improve them. Drawing and putting the video together is ordinary code.${last ? ` Last changed ${esc(when(last))}, Dhaka time.` : ""}</small></p>`, { msg: url.searchParams.get("msg") ?? "" });
}
