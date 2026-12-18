import { env } from "cloudflare:workers";
import { describe, expect, it } from "vitest";
import worker from "../src/index";
import { MAX_FAILURES } from "../src/password";

const ORIGIN = "https://dash.example.com";
const PW = "correct-horse-battery";
const on = { ...env, DASHBOARD_PASSWORD: PW };
const call = (req: Request, e: any = on) => worker.fetch(req, e);

const login = (password: string, origin = ORIGIN) =>
  call(new Request(`${ORIGIN}/login`, {
    method: "POST",
    headers: { Origin: origin, "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ password }).toString(),
  }));

const cookieFrom = (res: Response) => (res.headers.get("set-cookie") ?? "").split(";")[0];

describe("optional password sign-in", () => {
  it("is off without the secret: Raiyan's behaviour is unchanged", async () => {
    expect((await call(new Request(`${ORIGIN}/`), env)).status).toBe(403);
    expect((await call(new Request(`${ORIGIN}/login`), env)).status).toBe(403);
  });

  it("is off when the password is too short", async () => {
    expect((await call(new Request(`${ORIGIN}/`), { ...env, DASHBOARD_PASSWORD: "abc" })).status).toBe(403);
  });

  it("sends a signed-out browser to the sign-in page", async () => {
    const res = await call(new Request(`${ORIGIN}/videos`));
    expect(res.status).toBe(303);
    expect(res.headers.get("location")).toBe("/login");
    const form = await call(new Request(`${ORIGIN}/login`));
    expect(form.status).toBe(200);
    expect(await form.text()).toContain('type="password"');
  });

  it("refuses a wrong password and sets no cookie", async () => {
    const res = await login("wrong-password-here");
    expect(res.status).toBe(401);
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("refuses a sign-in posted from another site", async () => {
    const res = await login(PW, "https://evil.example.com");
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("signs in with the right password and then opens pages", async () => {
    const res = await login(PW);
    expect(res.status).toBe(303);
    const cookie = cookieFrom(res);
    expect(res.headers.get("set-cookie")).toMatch(/HttpOnly; SameSite=Strict; Secure/);
    const home = await call(new Request(`${ORIGIN}/`, { headers: { Cookie: cookie } }));
    expect(home.status).toBe(200);
  });

  it("rejects a forged or old-password cookie", async () => {
    const exp = Math.floor(Date.now() / 1000) + 3600;
    const forged = await call(new Request(`${ORIGIN}/`, { headers: { Cookie: `dash_session=${exp}.${"0".repeat(64)}` } }));
    expect(forged.status).toBe(303);
    const cookie = cookieFrom(await login(PW));
    const changed = { ...env, DASHBOARD_PASSWORD: "a-new-password-123" };
    expect((await call(new Request(`${ORIGIN}/`, { headers: { Cookie: cookie } }), changed)).status).toBe(303);
  });

  it("still needs a same-site Origin for changes after sign-in", async () => {
    const cookie = cookieFrom(await login(PW));
    const res = await call(new Request(`${ORIGIN}/settings`, { method: "POST", headers: { Cookie: cookie, Origin: "https://evil.example.com" } }));
    expect(res.status).toBe(403);
  });

  it("logs out", async () => {
    const res = await call(new Request(`${ORIGIN}/logout`));
    expect(res.headers.get("set-cookie")).toMatch(/Max-Age=0/);
  });

  it("pauses sign-in after too many wrong tries, even with the right password", async () => {
    const now = Math.floor(Date.now() / 1000);
    for (let i = 0; i < MAX_FAILURES; i++) await env.DB.prepare("INSERT INTO login_failures (at) VALUES (?)").bind(now).run();
    const res = await login(PW);
    expect(res.status).toBe(401);
    expect(await res.text()).toContain("Too many wrong tries");
    await env.DB.prepare("DELETE FROM login_failures").run();
  });

  it("forgets wrong tries older than an hour", async () => {
    const old = Math.floor(Date.now() / 1000) - 3601;
    for (let i = 0; i < MAX_FAILURES; i++) await env.DB.prepare("INSERT INTO login_failures (at) VALUES (?)").bind(old).run();
    expect((await login(PW)).status).toBe(303);
  });
});
