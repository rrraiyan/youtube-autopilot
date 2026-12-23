// Optional password sign-in, added alongside Cloudflare Access (which still works exactly as before).
// Off unless the DASHBOARD_PASSWORD secret is set, and ignored if it is shorter than MIN_LENGTH.
// A signed-in browser keeps a cookie "<expiry>.<signature>" (owner) or "<expiry>.i<invite id>.<signature>"
// (a collaborator who opened an invite link). Signatures are HMACs keyed by SESSION_SECRET plus the
// password, so changing the password signs everyone out, and a short password cannot be worked out
// from a cookie. Invite links need SESSION_SECRET; a revoked invite stops working at once.
import type { Env } from "./db";
import { CSP, emblem, THEME_CSS } from "./theme";

export const COOKIE = "dash_session";
export const MIN_LENGTH = 4;
// Lockout: after MAX_FAILURES wrong guesses within an hour, password sign-in pauses until the oldest
// falls out of the hour. Counted for everyone together, so many addresses cannot add up guesses.
export const MAX_FAILURES = 20;
const HOUR = 3600;
const DAYS = 30;
const enc = new TextEncoder();

/** A sign-out link for password and invite sessions; other sign-ins have nothing to sign out of here. */
export const signOut = (who: string): string =>
  who === "password" || who.startsWith("invite:") ? `<p class="center"><a href="/logout">Sign out</a></p>` : "";

export const passwordOn = (env: Env): boolean => (env.DASHBOARD_PASSWORD ?? "").length >= MIN_LENGTH;

async function hmac(secret: string, data: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const sig = new Uint8Array(await crypto.subtle.sign("HMAC", key, enc.encode(data)));
  return [...sig].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Constant-time comparison of two strings through their SHA-256 digests. */
async function same(a: string, b: string): Promise<boolean> {
  const [x, y] = await Promise.all([a, b].map(async (s) => new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)))));
  let diff = 0;
  for (let i = 0; i < x.length; i++) diff |= x[i] ^ y[i];
  return diff === 0;
}

function cookieValue(request: Request): string | null {
  for (const part of (request.headers.get("Cookie") ?? "").split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === COOKIE) return v.join("=");
  }
  return null;
}

const signingKey = (env: Env): string => `${env.SESSION_SECRET ?? ""}|${env.DASHBOARD_PASSWORD ?? ""}`;
export const invitesOn = (env: Env): boolean => passwordOn(env) && (env.SESSION_SECRET ?? "").length >= 32;

/** Who the session cookie belongs to: "password" (owner), "invite:<name>", or null. */
export async function sessionWho(request: Request, env: Env): Promise<string | null> {
  if (!passwordOn(env)) return null;
  const value = cookieValue(request);
  if (!value) return null;
  const parts = value.split(".");
  const exp = parts[0];
  const sig = parts[parts.length - 1];
  if (!/^\d+$/.test(exp) || Number(exp) <= Date.now() / 1000 || parts.length < 2 || parts.length > 3) return null;
  const signed = parts.slice(0, -1).join(".");
  if (!(await same(sig, await hmac(signingKey(env), signed)))) return null;
  if (parts.length === 2) return "password";
  const m = /^i(\d+)$/.exec(parts[1]);
  if (!m || !invitesOn(env)) return null;
  const row = await env.DB.prepare("SELECT name FROM invites WHERE id = ? AND revoked = 0").bind(Number(m[1])).first<{ name: string }>();
  if (!row) return null;
  await env.DB.prepare("UPDATE invites SET last_seen = ? WHERE id = ?").bind(new Date().toISOString(), Number(m[1])).run();
  return `invite:${row.name}`;
}

export const hasSession = async (request: Request, env: Env): Promise<boolean> => (await sessionWho(request, env)) !== null;

/** A session cookie; `who` is "" for the owner or "i<id>" for an invite. */
export async function sessionCookie(env: Env, url: URL, who = ""): Promise<string> {
  const exp = String(Math.floor(Date.now() / 1000) + DAYS * 86400);
  const signed = who ? `${exp}.${who}` : exp;
  const secure = url.protocol === "https:" ? "; Secure" : "";
  return `${COOKIE}=${signed}.${await hmac(signingKey(env), signed)}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; SameSite=Lax${secure}`;
}

export async function sha256hex(s: string): Promise<string> {
  return [...new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)))].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Opens an invite link: /join/<key>. */
export async function handleJoin(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/join\/([A-Za-z0-9_-]{20,100})$/.exec(url.pathname);
  if (!m || request.method !== "GET") return null;
  if (!invitesOn(env)) return html(`<p class="msg">Invite links are not switched on.</p>`, 403);
  const row = await env.DB.prepare("SELECT id FROM invites WHERE key_hash = ? AND revoked = 0").bind(await sha256hex(m[1])).first<{ id: number }>();
  if (!row) return html(`<p class="msg">This invite link is not valid any more. Ask for a new one.</p>`, 403);
  return new Response(null, { status: 303, headers: { location: "/", "set-cookie": await sessionCookie(env, url, `i${row.id}`) } });
}

const html = (body: string, status = 200, extra: Record<string, string> = {}) =>
  new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">` +
    `<title>Sign in</title><style>${THEME_CSS}</style></head><body><header class="mast">${emblem(190)}<div class="word">AUTOPILOT</div>` +
    `<p class="tag">ink · light · story</p></header><div class="gate">${body}</div></body></html>`,
    { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", "content-security-policy": CSP, ...extra } });

const form = (note = "") => html(`${note ? `<p class="msg">${note.replace(/<\/?p>/g, "")}</p>` : ""}<form method="post" action="/login">` +
  `<input type="password" name="password" autocomplete="current-password" placeholder="Password" required autofocus>` +
  `<button style="width:100%">Enter</button></form>`, note ? 401 : 200);

/** Handles /login and /logout. Returns null for any other path, or when password sign-in is off. */
export async function handleLogin(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  if (!passwordOn(env) || (url.pathname !== "/login" && url.pathname !== "/logout")) return null;
  const secure = url.protocol === "https:" ? "; Secure" : "";
  if (url.pathname === "/logout") {
    return new Response(null, { status: 303, headers: { location: "/login", "set-cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax${secure}` } });
  }
  if (request.method === "GET") return form();
  if (request.method !== "POST") return new Response("Method not allowed", { status: 405 });
  if (request.headers.get("Origin") !== url.origin) return form("<p>That request came from another site.</p>");
  const now = Math.floor(Date.now() / 1000);
  await env.DB.prepare("DELETE FROM login_failures WHERE at <= ?").bind(now - HOUR).run();
  const recent = await env.DB.prepare("SELECT COUNT(*) AS n FROM login_failures").first<{ n: number }>();
  if ((recent?.n ?? 0) >= MAX_FAILURES) return form("<p>Too many wrong tries. Password sign-in is paused for up to an hour.</p>");
  const given = String((await request.formData()).get("password") ?? "");
  if (!(await same(given, env.DASHBOARD_PASSWORD!))) {
    await env.DB.prepare("INSERT INTO login_failures (at) VALUES (?)").bind(now).run();
    await new Promise((r) => setTimeout(r, 1000)); // slows down guessing
    return form("<p>Wrong password.</p>");
  }
  return new Response(null, { status: 303, headers: { location: "/", "set-cookie": await sessionCookie(env, url) } });
}
