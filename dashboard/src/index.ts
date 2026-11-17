import { handleApi } from "./api";
import { requireOwner } from "./auth";
import type { Env } from "./db";
import { handlePages } from "./pages";

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) return handleApi(request, env);
    const who = await requireOwner(request, env);
    if (who instanceof Response) return who;
    return handlePages(request, env);
  },
};
