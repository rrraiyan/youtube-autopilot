import { handleApi } from "./api";
import { requireOwner } from "./auth";
import type { Env } from "./db";
import { handlePages } from "./pages";
import { handleLogin } from "./password";

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname.startsWith("/api/")) return handleApi(request, env);
    const login = await handleLogin(request, env);
    if (login) return login;
    const who = await requireOwner(request, env);
    if (who instanceof Response) return who;
    return handlePages(request, env);
  },
};
