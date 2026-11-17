import { handleApi } from "./api";
import { requireOwner } from "./auth";
import type { Env } from "./db";

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) return handleApi(request, env);
    const who = await requireOwner(request, env);
    if (who instanceof Response) return who;
    if (request.method === "GET" && url.pathname === "/") {
      return new Response("<!doctype html><meta charset=\"utf-8\"><title>Dashboard</title><p>Dashboard</p>", {
        headers: { "content-type": "text/html; charset=utf-8" },
      });
    }
    return new Response("Not found", { status: 404 });
  },
};
