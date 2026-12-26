import { handleAis, handleChoicesApi } from "./ais";
import { handleApi } from "./api";
import { requireOwner } from "./auth";
import { handleChannelPages, handleChannelsApi } from "./channels";
import { appJs } from "./client";
import type { Env } from "./db";
import { handleLog, handleLogApi } from "./log";
import { handlePages } from "./pages";
import { handleJoin, handleLogin } from "./password";
import { handleTeam } from "./team";
import { handleStudio } from "./studio";
import { handleShortPages, handleShortsApi } from "./shorts";
import { handleCalendar, handlePostsApi } from "./posts";
import { handleShowPages, handleShowsApi } from "./shows";
import { handleEpisodePages, handleEpisodesApi, handleEngineStatus } from "./episodes";

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    const engineStatus = await handleEngineStatus(request, env);
    if (engineStatus) return engineStatus;
    if (url.pathname === "/app.js" && request.method === "GET") return appJs();
    const channelsApi = await handleChannelsApi(request, env);
    if (channelsApi) return channelsApi;
    const showsApi = await handleShowsApi(request, env);
    if (showsApi) return showsApi;
    const postsApi = await handlePostsApi(request, env);
    if (postsApi) return postsApi;
    const shortsApi = await handleShortsApi(request, env);
    if (shortsApi) return shortsApi;
    const episodesApi = await handleEpisodesApi(request, env);
    if (episodesApi) return episodesApi;
    const logApi = (await handleLogApi(request, env)) ?? (await handleChoicesApi(request, env));
    if (logApi) return logApi;
    if (url.pathname.startsWith("/api/")) return handleApi(request, env);
    const join = await handleJoin(request, env);
    if (join) return join;
    const login = await handleLogin(request, env);
    if (login) return login;
    const who = await requireOwner(request, env);
    if (who instanceof Response) return who;
    const ais = (await handleAis(request, env, who)) ?? (await handleLog(request, env));
    if (ais) return ais;
    return (await handleChannelPages(request, env, who)) ?? (await handleShowPages(request, env, who)) ?? (await handleStudio(request, env, who)) ?? (await handleTeam(request, env, who)) ?? (await handleCalendar(request, env, who)) ?? (await handleShortPages(request, env, who)) ?? (await handleEpisodePages(request, env, who)) ?? handlePages(request, env, who);
  },
};
