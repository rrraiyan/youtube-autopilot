import { env } from "cloudflare:workers";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { clearKeyCache } from "../src/auth";
import worker from "../src/index";

const ORIGIN = "https://dash.example.com";
let privateKey: CryptoKey;
let publicJwk: JsonWebKey;

const b64url = (data: ArrayBuffer | string): string => {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : new Uint8Array(data);
  let s = "";
  for (const b of bytes) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

async function makeJwt(claims: Record<string, unknown>, key: CryptoKey = privateKey): Promise<string> {
  const head = b64url(JSON.stringify({ alg: "RS256", kid: "k1", typ: "JWT" }));
  const body = b64url(JSON.stringify(claims));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(`${head}.${body}`));
  return `${head}.${body}.${b64url(sig)}`;
}

const good = () => ({ aud: [env.ACCESS_AUD], email: env.OWNER_EMAIL, exp: Math.floor(Date.now() / 1000) + 600 });

const call = (req: Request, e = env) => worker.fetch(req, e);
const page = (token?: string, init: RequestInit = {}, url = `${ORIGIN}/`) =>
  new Request(url, { ...init, headers: { ...(token ? { "Cf-Access-Jwt-Assertion": token } : {}), ...(init.headers ?? {}) } });

beforeAll(async () => {
  const pair = (await crypto.subtle.generateKey(
    { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
    true,
    ["sign", "verify"],
  )) as CryptoKeyPair;
  privateKey = pair.privateKey;
  publicJwk = { ...((await crypto.subtle.exportKey("jwk", pair.publicKey)) as JsonWebKey), kid: "k1" } as JsonWebKey;
});

beforeEach(() => {
  clearKeyCache();
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : (input as Request).url;
    if (url === `https://${env.ACCESS_TEAM_DOMAIN}/cdn-cgi/access/certs`) {
      return new Response(JSON.stringify({ keys: [publicJwk] }), { headers: { "content-type": "application/json" } });
    }
    throw new Error(`unexpected network call: ${url}`);
  });
});
afterEach(() => vi.restoreAllMocks());

describe("owner pages", () => {
  it("rejects_page_without_access_token", async () => {
    const res = await call(page());
    expect(res.status).toBe(403);
    expect(await res.text()).not.toContain("Dashboard</p>");
  });

  it("accepts_valid_access_jwt", async () => {
    const res = await call(page(await makeJwt(good())));
    expect(res.status).toBe(200);
  });

  it("rejects_wrong_email_or_aud_or_expired", async () => {
    const bads = [
      { ...good(), email: "someone@else.com" },
      { ...good(), aud: ["other"] },
      { ...good(), exp: Math.floor(Date.now() / 1000) - 10 },
    ];
    for (const claims of bads) expect((await call(page(await makeJwt(claims)))).status).toBe(403);
  });

  it("rejects_token_signed_with_another_key", async () => {
    const other = (await crypto.subtle.generateKey(
      { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
      true,
      ["sign", "verify"],
    )) as CryptoKeyPair;
    expect((await call(page(await makeJwt(good(), other.privateKey)))).status).toBe(403);
  });

  it("dev_no_auth_ignored_on_other_hosts", async () => {
    const dev = { ...env, DEV_NO_AUTH: "1" };
    expect((await call(page(undefined, {}, `${ORIGIN}/`), dev)).status).toBe(403);
    expect((await call(page(undefined, {}, "http://localhost:8787/"), dev)).status).toBe(200);
    expect((await call(page(undefined, {}, "http://127.0.0.1:8787/"), dev)).status).toBe(200);
    // switch off: localhost is not trusted by itself
    expect((await call(page(undefined, {}, "http://localhost:8787/"), { ...env, DEV_NO_AUTH: "" })).status).toBe(403);
  });

  it("owner_post_from_other_origin_rejected", async () => {
    const token = await makeJwt(good());
    const post = (origin?: string) =>
      call(page(token, { method: "POST", headers: origin ? { Origin: origin } : {} }, `${ORIGIN}/settings`));
    expect((await post("https://evil.example")).status).toBe(403);
    expect((await post()).status).toBe(403);
    expect((await post(ORIGIN)).status).not.toBe(403); // reaches the router (404 until pages exist)
  });
});

describe("engine token", () => {
  it("engine_api_401_without_or_with_wrong_token", async () => {
    const get = (auth?: string) =>
      call(new Request(`${ORIGIN}/api/state`, { headers: auth ? { Authorization: auth } : {} }));
    for (const auth of [undefined, "Bearer wrong", "Bearer ", "Basic engine-secret-token"]) {
      const res = await get(auth);
      expect(res.status).toBe(401);
      expect(await res.text()).not.toContain("settings");
    }
    expect((await get(`Bearer ${env.ENGINE_TOKEN}`)).status).toBe(200);
    expect((await call(new Request(`${ORIGIN}/api/state`, { headers: { Authorization: "Bearer x" } }), { ...env, ENGINE_TOKEN: "" })).status).toBe(401);
  });
});
