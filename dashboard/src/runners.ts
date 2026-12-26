// Whose Claude and keys do the work. Work runs on the keys of whoever starts it. The shared project on GitHub holds each
// person's keys under their name and runs each person's work separately; the dashboard only keeps track of whose is whose.
import { requireEngine } from "./auth";
import { Env, now } from "./db";

/** The name work is filed under: '' for the owner, 'invite:<name>' for a teammate. */
export const runnerOf = (who: string): string => (who.startsWith("invite:") ? who : "");
/** The name the cloud works under: whose keys it is using. */
export const cloudFor = (r: string): string => `The cloud, for ${runnerName(r) || "the owner"}`;
export const runnerName = (r: string): string => r.replace(/^invite:/, "");

/** Whose run is calling (the X-Person header; without it, the owner's), or the refusal. */
export async function requireRunner(request: Request, env: Env): Promise<{ runner: string } | Response> {
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  const person = request.headers.get("X-Person") ?? "";
  if (!person) return { runner: "" };
  const row = await env.DB.prepare("UPDATE invites SET engine_seen = ? WHERE name = ? COLLATE NOCASE AND revoked = 0 RETURNING name").bind(now(), person).first<{ name: string }>();
  return row ? { runner: `invite:${row.name}` } : new Response(JSON.stringify({ error: "no such person" }), { status: 403, headers: { "content-type": "application/json" } });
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
  const name = runnerName(runner), row = await env.DB.prepare("SELECT 1 FROM invites WHERE name = ? AND revoked = 0 AND engine_seen <> ''").bind(name).first();
  return row ? `It runs on ${name}'s own Claude and keys.` : `It waits until ${name}'s keys are added. Settings, then Team, lists them.`;
}
