import type { Env } from "./db";
import { hasSession, passwordOn } from "./password";

const enc = new TextEncoder();

export function forbidden(message = "Not allowed."): Response {
  return new Response(`<!doctype html><meta charset="utf-8"><title>Not allowed</title><p>${message}</p>`, {
    status: 403,
    headers: { "content-type": "text/html; charset=utf-8" },
  });
}

function b64urlToBytes(s: string): Uint8Array<ArrayBuffer> {
  const b64 = s.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(s.length / 4) * 4, "=");
  const bin = atob(b64);
  const out = new Uint8Array(new ArrayBuffer(bin.length));
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

const parseJson = (bytes: Uint8Array): any => JSON.parse(new TextDecoder().decode(bytes));

// Key cache: one entry per team domain, kept 1 hour. An unknown key id triggers one refetch, at most once a minute.
const keyCache = new Map<string, { at: number; keys: any[] }>();
export const clearKeyCache = (): void => keyCache.clear();

async function accessKeys(domain: string, force: boolean): Promise<any[]> {
  const hit = keyCache.get(domain);
  const age = hit ? Date.now() - hit.at : Infinity;
  if (hit && age < 3600_000 && !(force && age > 60_000)) return hit.keys;
  const res = await fetch(`https://${domain}/cdn-cgi/access/certs`);
  if (!res.ok) throw new Error(`certs ${res.status}`);
  const keys = ((await res.json()) as { keys?: any[] }).keys ?? [];
  keyCache.set(domain, { at: Date.now(), keys });
  return keys;
}

async function verifyJwt(token: string, env: Env): Promise<string | null> {
  const domain = env.ACCESS_TEAM_DOMAIN;
  if (!domain || !env.ACCESS_AUD || !env.OWNER_EMAIL) return null;
  const parts = token.split(".");
  if (parts.length !== 3) return null;
  const header = parseJson(b64urlToBytes(parts[0]));
  if (header.alg !== "RS256") return null;
  let keys = await accessKeys(domain, false);
  let jwk = keys.find((k) => k.kid === header.kid);
  if (!jwk) {
    keys = await accessKeys(domain, true);
    jwk = keys.find((k) => k.kid === header.kid);
  }
  if (!jwk) return null;
  const key = await crypto.subtle.importKey(
    "jwk",
    jwk,
    { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" },
    false,
    ["verify"],
  );
  const ok = await crypto.subtle.verify(
    "RSASSA-PKCS1-v1_5",
    key,
    b64urlToBytes(parts[2]),
    enc.encode(`${parts[0]}.${parts[1]}`),
  );
  if (!ok) return null;
  const claims = parseJson(b64urlToBytes(parts[1]));
  const aud = Array.isArray(claims.aud) ? claims.aud : [claims.aud];
  const nowSec = Date.now() / 1000;
  if (!aud.includes(env.ACCESS_AUD)) return null;
  if (typeof claims.exp !== "number" || claims.exp <= nowSec) return null;
  if (typeof claims.nbf === "number" && claims.nbf > nowSec + 60) return null;
  if (typeof claims.email !== "string" || claims.email.toLowerCase() !== env.OWNER_EMAIL.toLowerCase()) return null;
  return claims.email;
}

/** Returns the owner's email, or a 403 Response. Also refuses owner POSTs that do not come from this site. */
export async function requireOwner(request: Request, env: Env): Promise<string | Response> {
  const url = new URL(request.url);
  const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
  let who: string | null = null;
  if (env.DEV_NO_AUTH === "1" && local) {
    who = "dev";
  } else {
    const token = request.headers.get("Cf-Access-Jwt-Assertion");
    if (token) {
      try {
        who = await verifyJwt(token, env);
      } catch {
        who = null;
      }
    }
  }
  if (!who && (await hasSession(request, env))) who = "password";
  if (!who && passwordOn(env) && request.method === "GET") {
    return new Response(null, { status: 303, headers: { location: "/login" } });
  }
  if (!who) return forbidden("Please sign in through Cloudflare Access.");
  if (request.method !== "GET" && request.method !== "HEAD") {
    if (request.headers.get("Origin") !== url.origin) return forbidden("This request came from another site.");
  }
  return who;
}

async function digest(s: string): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(s)));
}

/** Bearer token check in constant time: compares SHA-256 digests byte by byte. */
export async function requireEngine(request: Request, env: Env): Promise<Response | null> {
  const unauthorized = () => new Response(JSON.stringify({ error: "unauthorized" }), {
    status: 401,
    headers: { "content-type": "application/json" },
  });
  const secret = env.ENGINE_TOKEN;
  const header = request.headers.get("Authorization") ?? "";
  const m = /^Bearer (.+)$/.exec(header);
  if (!secret || !m) return unauthorized();
  const [a, b] = await Promise.all([digest(m[1]), digest(secret)]);
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0 ? null : unauthorized();
}
