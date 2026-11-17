import type { Env } from "./db";

export interface DispatchResult {
  ok: boolean;
  message: string;
}

/** Starts the on-demand video workflow for one topic. Never throws; the page shows `message`. */
export async function dispatch(env: Env, ref: string, topicId: number): Promise<DispatchResult> {
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
    return { ok: false, message: "It will run at the next scheduled time." };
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
        body: JSON.stringify({ ref, inputs: { topic_id: String(topicId) } }),
      },
    );
    if (!res.ok) return { ok: false, message: `GitHub refused the request (status ${res.status}).` };
    return { ok: true, message: "Started. The video will appear here when it is ready." };
  } catch {
    return { ok: false, message: "Could not reach GitHub." };
  }
}
