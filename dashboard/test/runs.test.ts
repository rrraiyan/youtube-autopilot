import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it } from "vitest";
import worker from "../src/index";

const L = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1", GITHUB_TOKEN: "" };
const get = async (p: string) => (await worker.fetch(new Request(`${L}${p}`), owner)).text();
const post = (p: string) => worker.fetch(new Request(`${L}${p}`, { method: "POST", headers: { Origin: L } }), owner);
const engine = (p: string, body?: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${L}${p}`, { method: body === undefined ? "GET" : "POST", headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) }), env);

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM episodes").run();
  await env.DB.prepare("DELETE FROM engine_status").run();
});

describe("run controls", () => {
  it("Continue on a stopped run is handed to the engine once, then cleared", async () => {
    await engine("/api/episodes/ep01-v4", { title: "T", stage: "voices", status: "stopped" });
    const res = await post("/episodes/ep01-v4/continue");
    expect(decodeURIComponent(res.headers.get("location") ?? "")).toContain("at its next check");
    const list: any = await (await engine("/api/episodes")).json();
    expect(list.episodes[0]).toMatchObject({ id: "ep01-v4", resume: 1, status: "stopped" });
    expect(await get("/episodes/ep01-v4")).toContain("Continue asked");
    await engine("/api/episodes/ep01-v4", { resume_taken: true, status: "running" });
    expect(((await (await engine("/api/episodes")).json()) as any).episodes[0].resume).toBe(0);
  });

  it("Continue is refused on a run that is not stopped", async () => {
    await engine("/api/episodes/x", { status: "running" });
    await post("/episodes/x/continue");
    expect(((await (await engine("/api/episodes")).json()) as any).episodes[0].resume).toBe(0);
  });

  it("Start over flags a rerun; finished runs show it, running ones do not", async () => {
    await engine("/api/episodes/done1", { status: "approved", stage: "done" });
    await engine("/api/episodes/run1", { status: "running", stage: "voices" });
    const html = await get("/episodes/done1");
    expect(html).toContain("Start over");
    expect(await get("/episodes/run1")).not.toContain("/rerun");
    await post("/episodes/done1/rerun");
    expect(await get("/episodes/done1")).toContain("Start over asked");
  });

  it("without a GitHub key the cloud's own timer is explained, and only a very long wait is a problem", async () => {
    await engine("/api/episodes/run1", { status: "queued", stage: "script", title: "Busy" });
    let html = await get("/");
    expect(html).toContain("checks for new work by itself every few hours");
    expect(html).not.toContain("No signal");
    expect(html).not.toContain("Start the cloud now"); // it can't, without the key
    await env.DB.prepare("UPDATE episodes SET updated_at = ? WHERE id = 'run1'").bind(new Date(Date.now() - 13 * 3600_000).toISOString()).run();
    html = await get("/");
    expect(html).toContain("waited over 12 hours");
    expect(html).toContain("No signal");
    expect((await engine("/api/engine", { detail: "cloud" })).status).toBe(200);
    expect((await engine("/api/engine", { detail: "x" }, "wrong")).status).toBe(401);
    html = await get("/");
    expect(html).toContain("The cloud is working now");
    expect(html).not.toContain("No signal");
  });
});
