// Whose Claude does the work. Work the owner starts runs on the owner's engine; work a teammate starts waits for that
// teammate's own engine, which runs with their own Claude sign-in in their own copy of the project. The dashboard never
// holds anyone's Claude sign-in: Anthropic does not allow that, so each engine keeps its own.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { sha256hex } from "./password";

/** The name work is filed under: '' for the owner, 'invite:<name>' for a teammate. */
export const runnerOf = (who: string): string => (who.startsWith("invite:") ? who : "");
export const runnerName = (r: string): string => r.replace(/^invite:/, "");

/** Which engine is calling, or the refusal. */
export async function requireRunner(request: Request, env: Env): Promise<{ runner: string } | Response> {
  const denied = await requireEngine(request, env);
  if (!denied) return { runner: "" };
  const key = /^Bearer (te_[A-Za-z0-9_-]{30,60})$/.exec(request.headers.get("Authorization") ?? "")?.[1];
  const row = key ? await env.DB.prepare("SELECT id, name FROM invites WHERE engine_hash = ? AND revoked = 0").bind(await sha256hex(key)).first<{ id: number; name: string }>() : null;
  if (!row) return denied;
  await env.DB.prepare("UPDATE invites SET engine_seen = ? WHERE id = ?").bind(now(), row.id).run();
  return { runner: `invite:${row.name}` };
}

/** A list for one engine: everyone else's open work is shown as held, so it is never picked up on the wrong account. */
export function forRunner(rows: any[], runner: string): any[] {
  return rows.map((r) => {
    const x = { ...r };
    if ((r.run_by ?? "") !== runner) {
      if (["queued", "running", "waiting", "building", "painting"].includes(r.status)) x.status = "held";
      if ("resume" in x) x.resume = 0;
      if ("rerun" in x) x.rerun = 0;
    }
    if ("ideas_wanted" in x && (r.ideas_by ?? "") !== runner) x.ideas_wanted = 0;
    if ("settings_dirty" in x && runner) x.settings_dirty = 0;
    return x;
  });
}

/** What a teammate's work is waiting for; null for the owner's. */
export async function runnerWords(env: Env, runner: string): Promise<string | null> {
  if (!runner) return null;
  const name = runnerName(runner), row = await env.DB.prepare("SELECT 1 FROM invites WHERE name = ? AND revoked = 0 AND engine_hash <> ''").bind(name).first();
  return row ? `It runs on ${name}'s own Claude, at the next check of ${name}'s engine.` : `It waits until ${name} connects their own Claude, on the Team page.`;
}
