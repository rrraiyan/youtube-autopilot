import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const O = "https://dash.example.com";
const on: any = { ...env, DASHBOARD_PASSWORD: "pass", SESSION_SECRET: "s".repeat(40) };
const call = (req: Request, e: any = on) => worker.fetch(req, e);
const cookieOf = (res: Response) => (res.headers.get("set-cookie") ?? "").split(";")[0];
const form = (path: string, data: Record<string, string>, cookie: string) =>
  call(new Request(`${O}${path}`, { method: "POST", headers: { Origin: O, Cookie: cookie }, body: new URLSearchParams(data) }));
const ownerCookie = async () =>
  cookieOf(await form("/login", { password: "pass" }, ""));

async function invite(name: string): Promise<{ link: string; owner: string }> {
  const owner = await ownerCookie();
  const html = await (await form("/team/invite", { name }, owner)).text();
  const link = /(https:\/\/dash\.example\.com\/join\/[A-Za-z0-9_-]+)/.exec(html)![1];
  return { link, owner };
}

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM invites").run();
  await env.DB.prepare("DELETE FROM login_failures").run();
});

describe("team invite links", () => {
  it("lets a collaborator in without a password and shows their name", async () => {
    const { link } = await invite("Raiyan");
    const joined = await call(new Request(link));
    expect(joined.status).toBe(303);
    const c = cookieOf(joined);
    expect((await call(new Request(`${O}/episodes`, { headers: { Cookie: c } }))).status).toBe(200);
    expect((await call(new Request(`${O}/videos`, { headers: { Cookie: c } }))).status).toBe(200);
    expect((await env.DB.prepare("SELECT last_seen FROM invites").first<any>()).last_seen).not.toBe("");
  });

  it("keeps only a hash of the link", async () => {
    const { link } = await invite("A");
    const key = link.split("/join/")[1];
    const row: any = await env.DB.prepare("SELECT key_hash FROM invites").first();
    expect(row.key_hash).not.toContain(key);
  });

  it("refuses unknown links", async () => {
    expect((await call(new Request(`${O}/join/${"x".repeat(32)}`))).status).toBe(403);
  });

  it("switching a link off signs that person out", async () => {
    const { link, owner } = await invite("B");
    const c = cookieOf(await call(new Request(link)));
    const id = (await env.DB.prepare("SELECT id FROM invites").first<any>()).id;
    await form("/team/revoke", { id: String(id) }, owner);
    expect((await call(new Request(`${O}/episodes`, { headers: { Cookie: c } }))).status).toBe(303);
    expect((await call(new Request(link))).status).toBe(403);
  });

  it("collaborators cannot manage the team", async () => {
    const { link } = await invite("C");
    const c = cookieOf(await call(new Request(link)));
    const own = await call(new Request(`${O}/team`, { headers: { Cookie: c } }));
    expect(await own.text()).not.toContain("/team/invite"); // only their own engine, not the team
    for (const p of ["invite", "revoke"]) expect((await call(new Request(`${O}/team/${p}`, { method: "POST", headers: { Cookie: c, Origin: O }, body: new URLSearchParams({ name: "X", id: "1" }) }))).status).toBe(403);
  });

  it("invites stay off without a session secret", async () => {
    expect((await call(new Request(`${O}/join/${"x".repeat(32)}`), { ...env, DASHBOARD_PASSWORD: "pass" })).status).toBe(403);
  });

  it("every page carries the new look", async () => {
    const owner = await ownerCookie();
    for (const p of ["/", "/videos", "/topics", "/comments", "/settings", "/episodes", "/team"]) {
      const html = await (await call(new Request(`${O}${p}`, { headers: { Cookie: owner } }))).text();
      expect(html, p).toContain('class="emblem"');
    }
  });
});
