import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const get = (p: string, headers = {}) => worker.fetch(new Request(`${L}${p}`, { headers }), owner);
const post = (p: string, data: Record<string, string> = {}) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L }, body: new URLSearchParams(data) }), owner);
const engine = (p: string, body: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" }, body: JSON.stringify(body) }), env);
const short = (over = {}) => ({ title: "Sold <b>", description: "d", tags: ["comedy", "#dhaka"], headline: "h", why: "w", seconds: 31.4, stamp: "a1", file: "out/ep/short 1.mp4", cover: "", preview: btoa("0123456789"), ...over });
const row = (n = 1) => env.DB.prepare("SELECT title, tags, status, stamp FROM shorts WHERE n = ?").bind(n).first<any>();

beforeEach(async () => {
  for (const t of ["shorts", "episodes"]) await env.DB.prepare(`DELETE FROM ${t}`).run();
  await engine("/api/episodes/ep", { title: "Ep", stage: "done", status: "awaiting_approval" });
});

describe("shorts", () => {
  it("needs the engine token and refuses bad data", async () => {
    expect((await engine("/api/episodes/ep/shorts/1", short(), "wrong")).status).toBe(401);
    for (const bad of [{ title: "" }, { cover: "javascript:1" }, { preview: "%%" }, { stamp: "" }]) expect((await engine("/api/episodes/ep/shorts/1", short(bad))).status).toBe(400);
    expect(await row()).toBeNull();
  });

  it("shows on the episode page, escaped, and plays in ranges", async () => {
    expect((await engine("/api/episodes/ep/shorts/1", short())).status).toBe(200);
    const html = await (await get("/episodes/ep")).text();
    expect(html).toContain("Sold &lt;b&gt;");
    expect(html).toContain('src="/episodes/ep/shorts/1/preview.mp4"');
    expect(await (await get("/episodes/ep/shorts/1/preview.mp4")).text()).toBe("0123456789");
    const part = await get("/episodes/ep/shorts/1/preview.mp4", { Range: "bytes=2-4" });
    expect([part.status, part.headers.get("content-range"), await part.text()]).toEqual([206, "bytes 2-4/10", "234"]);
    expect(await (await get("/episodes/ep/shorts/1/preview.mp4", { Range: "bytes=-3" })).text()).toBe("789");
    expect((await get("/episodes/ep/shorts/1/preview.mp4", { Range: "bytes=50-" })).status).toBe(416);
  });

  it("the preview needs a sign-in", async () => {
    await engine("/api/episodes/ep/shorts/1", short());
    const res = await worker.fetch(new Request(`${L}/episodes/ep/shorts/1/preview.mp4`, { redirect: "manual" }), env);
    expect(res.headers.get("content-type") ?? "").not.toContain("video");
  });

  it("approve keeps edits; the same cut sent again keeps the decision; a new cut starts over", async () => {
    await engine("/api/episodes/ep/shorts/1", short());
    await post("/episodes/ep/shorts/1/approve", { title: "Better", description: "x", tags: "#one, two" });
    expect(await row()).toMatchObject({ title: "Better", tags: "one two", status: "approved" });
    await engine("/api/episodes/ep/shorts/1", short());
    expect(await row()).toMatchObject({ title: "Better", status: "approved" });
    await engine("/api/episodes/ep/shorts/1", short({ stamp: "b2" }));
    expect(await row()).toMatchObject({ status: "awaiting_approval", stamp: "b2" });
  });

  it("approve all, reject, and leftovers removed when fewer come", async () => {
    for (const n of [1, 2, 3]) await engine(`/api/episodes/ep/shorts/${n}`, short());
    await post("/episodes/ep/shorts/2/reject");
    await post("/episodes/ep/shorts/approve-all");
    expect([(await row(1)).status, (await row(2)).status, (await row(3)).status]).toEqual(["approved", "rejected", "approved"]);
    await engine("/api/episodes/ep/shorts", { count: 2, episode: { title: "Full", description: "D", tags: ["a"] } });
    expect(await row(3)).toBeNull();
    expect(await (await get("/episodes/ep")).text()).toContain('value="Full"');
    await post("/episodes/ep/texts", { title: "Mine", description: "", tags: "" });
    await engine("/api/episodes/ep/shorts", { count: 2, episode: { title: "Full" } });
    expect(await (await get("/episodes/ep")).text()).toContain('value="Mine"');
  });

  it("Today keeps an approved episode while its Shorts wait", async () => {
    await engine("/api/episodes/ep/shorts/1", short());
    await post("/episodes/ep/approve");
    expect(await (await get("/")).text()).toContain("1 Short to approve");
    await post("/episodes/ep/shorts/1/approve");
    expect(await (await get("/")).text()).toContain("Nothing waiting for approval.");
  });
});
