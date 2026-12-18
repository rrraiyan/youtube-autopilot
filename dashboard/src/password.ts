// Optional password sign-in, added alongside Cloudflare Access (which still works exactly as before).
// Off unless the DASHBOARD_PASSWORD secret is set, and ignored if it is shorter than MIN_LENGTH.
// A signed-in browser keeps a cookie "<expiry>.<signature>"; the signature is an HMAC keyed by the
// password, so changing the password signs everyone out.
import type { Env } from "./db";

export const COOKIE = "dash_session";
export const MIN_LENGTH = 4;
// Lockout: after MAX_FAILURES wrong guesses within an hour, password sign-in pauses until the oldest
// falls out of the hour. Counted for everyone together, so many addresses cannot add up guesses.
export const MAX_FAILURES = 20;
const HOUR = 3600;
const DAYS = 30;
const enc = new TextEncoder();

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

/** True if the request carries a valid, unexpired session cookie. */
export async function hasSession(request: Request, env: Env): Promise<boolean> {
  if (!passwordOn(env)) return false;
  const value = cookieValue(request);
  if (!value) return false;
  const [exp, sig] = value.split(".");
  if (!exp || !sig || !/^\d+$/.test(exp) || Number(exp) <= Date.now() / 1000) return false;
  return same(sig, await hmac(env.DASHBOARD_PASSWORD!, exp));
}

const html = (body: string, status = 200, extra: Record<string, string> = {}) =>
  new Response(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">` +
    `<title>Sign in</title><style>body{font:16px system-ui;max-width:22rem;margin:4rem auto;padding:0 1rem}` +
    `input,button{font:inherit;width:100%;padding:.6rem;margin:.4rem 0;box-sizing:border-box}</style>${body}`,
    { status, headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store", ...extra } });

const form = (note = "") => html(`<h1>Dashboard</h1>${note}<form method="post" action="/login">` +
  `<input type="password" name="password" autocomplete="current-password" placeholder="Password" required autofocus>` +
  `<button>Sign in</button></form>`, note ? 401 : 200);

/** Handles /login and /logout. Returns null for any other path, or when password sign-in is off. */
export async function handleLogin(request: Request, env: Env): Promise<Response | null> {
  const url = new URL(request.url);
  if (!passwordOn(env) || (url.pathname !== "/login" && url.pathname !== "/logout")) return null;
  const secure = url.protocol === "https:" ? "; Secure" : "";
  if (url.pathname === "/logout") {
    return new Response(null, { status: 303, headers: { location: "/login", "set-cookie": `${COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict${secure}` } });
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
  const exp = String(Math.floor(Date.now() / 1000) + DAYS * 86400);
  const cookie = `${COOKIE}=${exp}.${await hmac(env.DASHBOARD_PASSWORD!, exp)}; Path=/; Max-Age=${DAYS * 86400}; HttpOnly; SameSite=Strict${secure}`;
  return new Response(null, { status: 303, headers: { location: "/", "set-cookie": cookie } });
}
