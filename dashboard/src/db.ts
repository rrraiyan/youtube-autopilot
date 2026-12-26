export interface Env {
  DB: D1Database;
  DEV_NO_AUTH?: string;
  ENGINE_TOKEN?: string;
  GITHUB_TOKEN?: string;
  GITHUB_REPO?: string;
  ACCESS_TEAM_DOMAIN?: string;
  ACCESS_AUD?: string;
  OWNER_EMAIL?: string;
  DASHBOARD_PASSWORD?: string;
  GITHUB_REF?: string;
  YOUTUBE_CLIENT_ID?: string;
  YOUTUBE_CLIENT_SECRET?: string;
  SESSION_SECRET?: string;
  S3_ENDPOINT?: string;
  S3_BUCKET?: string;
  S3_REGION?: string;
  S3_ACCESS_KEY_ID?: string;
  S3_SECRET_ACCESS_KEY?: string;
}

export const DEFAULT_SETTINGS: Record<string, string> = {
  active_profile: "geography",
  topic_mode: "manual",
  video_approval: "on",
  reply_approval: "on",
  reply_daily_cap: "20",
  learned_notes: "",
  github_ref: "main",
};

export const now = (): string => new Date().toISOString();

export async function getSettings(env: Env): Promise<Record<string, string>> {
  const out = { ...DEFAULT_SETTINGS };
  const rows = await env.DB.prepare("SELECT key, value FROM settings").all<{ key: string; value: string }>();
  for (const r of rows.results) out[r.key] = r.value;
  const profile = out.active_profile;
  if (!(`keywords:${profile}` in out)) out[`keywords:${profile}`] = "";
  return out;
}

export async function setSetting(env: Env, key: string, value: string): Promise<void> {
  await env.DB.prepare("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value")
    .bind(key, value)
    .run();
}

export function decideStatement(env: Env, kind: string, ref: string, action: string, before = "", after = "", note = "") {
  return env.DB.prepare(
    "INSERT INTO decisions (kind, ref, action, before, after, note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
  ).bind(kind, ref, action, before, after, note, now());
}

export async function decide(
  env: Env,
  kind: "video" | "topic" | "reply",
  ref: string,
  action: "approve" | "reject" | "edit" | "note",
  before = "",
  after = "",
  note = "",
): Promise<void> {
  await decideStatement(env, kind, ref, action, before, after, note).run();
}
