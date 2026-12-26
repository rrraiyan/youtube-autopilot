// Whether work that should be moving is still heard from. A run says every minute that it is alive: the shows cloud once per
// person, an explainer for itself. This only warns; nothing is stopped or started here.
import type { Env } from "./db";
import { when } from "./posts";
import { runnerName } from "./runners";

const MIN = 60_000;
const SILENT = 15 * MIN;
const JOB = 330 * MIN; // longer than GitHub lets an explainer run: for one that never sent a signal, whose steps can take long
export const LATE = { button: 30 * MIN, timer: 12 * 60 * MIN }; // the timer is set for every 3 hours, but GitHub can skip or delay a turn

/** `heard`: the last signal of each source, as "<person>|shows", "<person>|run" (any explainer of theirs) and "run:<video>". */
export interface Signals { heard: Map<string, string>; connected: Set<string>; button: boolean }
export interface Work { status: string; detail?: string; run_by?: string; updated_at: string; video?: number | null }
export interface Quiet { chip: string; text: string }

export async function signals(env: Env): Promise<Signals> {
  const [rows, owner, people] = await env.DB.batch([
    env.DB.prepare("SELECT person, source, updated_at FROM allowance ORDER BY updated_at"),
    env.DB.prepare("SELECT seen_at FROM engine_status WHERE id = 1"),
    env.DB.prepare("SELECT name FROM invites WHERE revoked = 0 AND engine_seen <> ''"),
  ]);
  const heard = new Map<string, string>();
  for (const r of rows.results as { person: string; source: string; updated_at: string }[]) {
    if (r.source === "shows") heard.set(`${r.person}|shows`, r.updated_at);
    else heard.set(r.source, r.updated_at).set(`${r.person}|run`, r.updated_at);
  }
  const seen = (owner.results[0] as { seen_at: string } | undefined)?.seen_at;
  if (seen) heard.set("|shows", seen);
  return { heard, connected: new Set(["", ...(people.results as { name: string }[]).map((p) => `invite:${p.name}`)]), button: Boolean(env.GITHUB_TOKEN && env.GITHUB_REPO) };
}

const past = (at: string | undefined, ms: number): boolean => Date.now() - Date.parse(at ?? "") > ms; // false without a time

/** The warning for a piece of work, or null while all is well. Paused work waits on purpose, so it is never quiet. */
export function quiet(w: Work, s: Signals): Quiet | null {
  const by = w.run_by ?? "", explainer = w.video !== undefined;
  if (["running", "building", "painting", "making"].includes(w.status)) {
    if (/^Waiting for the free|trying again/.test(w.detail ?? "")) return null;
    const own = s.heard.get(explainer ? `run:${w.video}` : `${by}|shows`), last = own && own > w.updated_at ? own : w.updated_at;
    return past(last, own || !explainer ? SILENT : JOB) ? { chip: "No signal", text: `Last heard from ${when(last)}, Dhaka time. It may have stopped.` } : null;
  }
  if (w.status !== "queued" || !past(w.updated_at, s.button ? LATE.button : LATE.timer)) return null;
  const busy = s.heard.get(`${by}|${explainer ? "run" : "shows"}`);
  if (busy && !past(busy, SILENT)) return null; // it does one thing at a time, and this comes next
  const since = `In line since ${when(w.updated_at)}, Dhaka time`;
  return s.connected.has(by) ? { chip: "No signal", text: `${since}, and the cloud hasn't started on it.` } : { chip: "Keys missing", text: `${since}. ${runnerName(by)}'s keys aren't added yet.` };
}

/** SQL for when an explainer (topics t) was last asked to start at once, and by whom; null if it only waits for Monday. */
export const ASKED = `(SELECT CASE WHEN a.status = '' THEN a.created_at || '|' || a.author END FROM activity a WHERE a.ref = 't:' || t.id AND a.kind = 'step'
  AND (a.status <> '' OR a.text IN ('Explainer started.', 'Asked to make this one now.')) ORDER BY a.id DESC LIMIT 1)`;

/** The same for an explainer: `t` is its topic's status, its video while one is being made, and ASKED. */
export function quietExplainer(t: { status: string; video?: number | null; updated_at?: string | null; asked?: string | null }, s: Signals): Quiet | null {
  if (t.status === "making") return t.video ? quiet({ status: "making", video: t.video, updated_at: t.updated_at ?? "" }, s) : null;
  if (t.status !== "approved" || !t.asked || !s.button) return null;
  const [at, author] = t.asked.split(/\|(.*)/s);
  return quiet({ status: "queued", video: null, updated_at: at, run_by: author === "owner" ? "" : `invite:${author}` }, s);
}
