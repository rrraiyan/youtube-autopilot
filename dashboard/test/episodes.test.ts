import { env } from "cloudflare:workers";
import { beforeEach, describe, expect, it, vi } from "vitest";
import worker from "../src/index";

const LOCAL = "http://localhost";
const owner: any = { ...env, DEV_NO_AUTH: "1" };
const engine = (path: string, body?: unknown, token = "engine-secret-token") =>
  worker.fetch(new Request(`${LOCAL}${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, "content-type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  }), env);
const get = (path: string) => worker.fetch(new Request(`${LOCAL}${path}`), owner);
const post = (path: string, form: Record<string, string> = {}) =>
  worker.fetch(new Request(`${LOCAL}${path}`, { method: "POST", headers: { Origin: LOCAL }, body: new URLSearchParams(form) }), owner);

beforeEach(async () => {
  await env.DB.prepare("DELETE FROM episodes").run();
});

describe("episodes engine API", () => {
  it("needs the engine token", async () => {
    expect((await engine("/api/episodes/ep01", { stage: "logic" }, "wrong")).status).toBe(401);
  });

  it("creates, updates and appends to the log", async () => {
    expect((await engine("/api/episodes/ep01-v4", { title: "সাতটার Meeting", series: "bangla-comedy", episode_file: "series/x.json", stage: "logic", log_append: "run started" })).status).toBe(200);
    await engine("/api/episodes/ep01-v4", { stage: "voices", status: "waiting", detail: "Gemini allowance", log_append: "voices: stopped" });
    const row: any = await env.DB.prepare("SELECT * FROM episodes WHERE id = 'ep01-v4'").first();
    expect(row.stage).toBe("voices");
    expect(row.status).toBe("waiting");
    expect(row.title).toBe("সাতটার Meeting");
    expect(row.log).toBe("run started\nvoices: stopped\n");
  });

  it("rejects bad ids, stages and video links", async () => {
    expect((await engine("/api/episodes/bad%20id", {})).status).toBe(400);
    expect((await engine("/api/episodes/ep01", { stage: "dance" })).status).toBe(400);
    expect((await engine("/api/episodes/ep01", { video_url: "javascript:alert(1)" })).status).toBe(400);
  });

  it("does not undo the owner's approval unless a new run starts", async () => {
    await engine("/api/episodes/ep01", { stage: "done", status: "awaiting_approval" });
    const r = await post("/episodes/ep01/approve");
    expect(r.headers.get("location")).toContain("Approved");
    expect((await env.DB.prepare("SELECT status FROM episodes").first<any>()).status).toBe("approved");
    await engine("/api/episodes/ep01", { stage: "done", status: "awaiting_approval" });
    expect((await env.DB.prepare("SELECT status FROM episodes").first<any>()).status).toBe("approved");
    await engine("/api/episodes/ep01", { stage: "logic", status: "running" });
    expect((await env.DB.prepare("SELECT status FROM episodes").first<any>()).status).toBe("running");
  });

  it("shows a rerun request to the runner and clears it when taken", async () => {
    await engine("/api/episodes/ep01", { stage: "done", status: "awaiting_approval" });
    await post("/episodes/ep01/rerun");
    expect((await (await engine("/api/episodes/ep01")).json() as any).rerun).toBe(1);
    await engine("/api/episodes/ep01", { rerun_taken: true, stage: "logic" });
    expect((await (await engine("/api/episodes")).json() as any).episodes[0].rerun).toBe(0);
  });
});

describe("episodes owner pages", () => {
  it("are locked without sign-in", async () => {
    expect((await worker.fetch(new Request("https://dash.example.com/episodes"), env)).status).toBe(403);
  });

  it("list and show an episode with its report, escaped", async () => {
    await engine("/api/episodes/ep01", { title: "<b>x</b>", stage: "voices", logic_report: "# Report\nhole 1", log_append: "line" });
    const list = await (await get("/episodes")).text();
    expect(list).toContain("&lt;b&gt;x&lt;/b&gt;");
    const one = await (await get("/episodes/ep01")).text();
    expect(one).toContain("hole 1");
    expect(one).not.toContain("Approve"); // only a finished run can be approved
  });

  it("approve writes a decision; a cross-site post is refused", async () => {
    await engine("/api/episodes/ep01", { stage: "done", status: "awaiting_approval" });
    const evil = await worker.fetch(new Request(`${LOCAL}/episodes/ep01/approve`, { method: "POST", headers: { Origin: "https://evil.example.com" } }), owner);
    expect(evil.status).toBe(403);
    expect((await post("/episodes/ep01/approve")).status).toBe(303);
    const d: any = await env.DB.prepare("SELECT * FROM decisions WHERE kind = 'episode' ORDER BY id DESC").first();
    expect(d.action).toBe("approve");
  });

  it("rerun starts the cloud job when GitHub is connected", async () => {
    await engine("/api/episodes/ep01", { stage: "done", episode_file: "series/bangla-comedy/episodes/ep01.json" });
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const res = await post("/episodes/ep01/rerun");
    expect(spy.mock.calls[0][0]).toContain("shows-engine.yml");
    expect(decodeURIComponent(res.headers.get("location") ?? "")).toContain("cloud engine is starting");
    spy.mockRestore();
  });

  it("saves a note", async () => {
    await engine("/api/episodes/ep01", { stage: "done" });
    await post("/episodes/ep01/note", { note: "make Samira meaner" });
    expect((await env.DB.prepare("SELECT note FROM episodes").first<any>()).note).toBe("make Samira meaner");
  });
});
