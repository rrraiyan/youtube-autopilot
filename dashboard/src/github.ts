import type { Env } from "./db";
import { by } from "./ui";

export interface DispatchResult {
  ok: boolean;
  message: string;
}

/** Starts the on-demand video workflow for one topic, on the keys of whoever asked. Never throws; the page shows `message`. */
export async function dispatch(env: Env, ref: string, topicId: number, who: string): Promise<DispatchResult> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
    return { ok: false, message: "It will run at the next scheduled time, Monday at noon." };
  }
  try {
    const res = await fetch(
      `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/engine-make.yml/dispatches`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          Accept: "application/vnd.github+json",
          "User-Agent": "youtube-autopilot-dashboard",
          "content-type": "application/json",
        },
        body: JSON.stringify({ ref, inputs: { topic_id: String(topicId), person: by(who).toLowerCase() } }),
      },
    );
    if (!res.ok) return { ok: false, message: `GitHub refused the request (status ${res.status}).` };
    return { ok: true, message: "Started. The video will appear here when it is ready." };
  } catch {
    return { ok: false, message: "Could not reach GitHub." };
  }
}

/** Starts the cloud engine for shows, which does whatever is waiting here. Null when GitHub is not connected. Never throws. */
export async function startShowsEngine(env: Env): Promise<DispatchResult | null> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return null;
  const waits = "The request is saved and waits for the cloud's next check.";
  try {
    const res = await fetch(`https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/shows-engine.yml/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json", "User-Agent": "youtube-autopilot-dashboard", "content-type": "application/json" },
      body: JSON.stringify({ ref: "main" }),
    });
    return res.ok ? { ok: true, message: "The cloud is starting. It takes a few minutes to show here." } : { ok: false, message: `The cloud could not be started (status ${res.status}). ${waits}` };
  } catch {
    return { ok: false, message: `GitHub could not be reached. ${waits}` };
  }
}
