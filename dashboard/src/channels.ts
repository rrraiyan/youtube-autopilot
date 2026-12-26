// YouTube channels: connect as many as you like, each on Google's own page, and choose which one every show posts to.
// Google's permission (the refresh token) is kept encrypted with a key made from SESSION_SECRET and never leaves this worker:
// the engine asks for a pass that lasts an hour, and only for a show that has a channel. The app can upload videos and read
// figures; it cannot delete or edit anything on a channel.
import { requireEngine } from "./auth";
import { Env, now } from "./db";
import { by, count, esc, form, page, redirect } from "./ui";

const SCOPES = ["youtube.upload", "youtube.readonly", "yt-analytics.readonly"].map((s) => `https://www.googleapis.com/auth/${s}`);
const COOKIE = "yt_state";
const ENDED = "YouTube's permission has ended. Connect the channel again; nothing is posted until then.";
const SLUG = /^[a-z0-9][a-z0-9-]{0,60}$/;
const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status, headers: { "content-type": "application/json", "cache-control": "no-store" } });

interface ChannelRow { id: string; title: string; handle: string; token: string; problem: string; created_by: string; created_at: string }

const secretOk = (env: Env): boolean => (env.SESSION_SECRET ?? "").length >= 32;
export const channelsOn = (env: Env): boolean => Boolean(env.YOUTUBE_CLIENT_ID && env.YOUTUBE_CLIENT_SECRET) && secretOk(env);

// ---------- keeping the permission ----------

const bytes = (s: string) => new TextEncoder().encode(s);
const b64 = (b: Uint8Array) => btoa(String.fromCharCode(...b));
const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

async function lockKey(env: Env): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey("raw", bytes(env.SESSION_SECRET!), "HKDF", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "HKDF", hash: "SHA-256", salt: new Uint8Array(0), info: bytes("youtube-channels") }, base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
}
/** Locked to one channel's id, so a stored value cannot be moved to another channel. */
export async function lock(env: Env, id: string, text: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  return `${b64(iv)}.${b64(new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: bytes(id) }, await lockKey(env), bytes(text))))}`;
}
export async function unlock(env: Env, id: string, stored: string): Promise<string | null> {
  try {
    const [iv, data] = stored.split(".").map(unb64);
    return new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv, additionalData: bytes(id) }, await lockKey(env), data));
  } catch { return null; } // SESSION_SECRET was changed: the channel has to be connected again
}

const ask = (env: Env, fields: Record<string, string>) => fetch("https://oauth2.googleapis.com/token", {
  method: "POST", body: new URLSearchParams({ client_id: env.YOUTUBE_CLIENT_ID!, client_secret: env.YOUTUBE_CLIENT_SECRET!, ...fields }) });

// ---------- engine side ----------

/** GET /api/youtube: shows that post to a channel connected here. POST /api/youtube/<show>/pass: an hour's access to it. */
export async function handleChannelsApi(request: Request, env: Env): Promise<Response | null> {
  const path = new URL(request.url).pathname, m = /^\/api\/youtube\/([^/]+)\/pass$/.exec(path);
  if (path !== "/api/youtube" && !m) return null;
  const denied = await requireEngine(request, env);
  if (denied) return denied;
  if (!m) {
    if (request.method !== "GET") return json({ error: "not found" }, 404);
    const rows = channelsOn(env) ? (await env.DB.prepare("SELECT s.slug FROM shows s JOIN channels c ON c.id = s.channel WHERE c.problem = '' ORDER BY s.slug").all<{ slug: string }>()).results : [];
    return json({ shows: rows.map((r) => r.slug) });
  }
  if (request.method !== "POST" || !SLUG.test(m[1])) return json({ error: "not found" }, 404);
  const c = channelsOn(env) ? await env.DB.prepare("SELECT c.* FROM shows s JOIN channels c ON c.id = s.channel WHERE s.slug = ?").bind(m[1]).first<ChannelRow>() : null;
  if (!c) return json({ error: "no channel" }, 404);
  const refresh = await unlock(env, c.id, c.token);
  let res: Response | null = null, body: any = {};
  if (refresh) {
    try { res = await ask(env, { grant_type: "refresh_token", refresh_token: refresh }); body = await res.json(); } catch { return json({ error: "Google could not be reached" }, 502); }
  }
  if (res?.ok && typeof body.access_token === "string") return json({ access_token: body.access_token });
  if (refresh && body?.error !== "invalid_grant") return json({ error: "Google refused" }, 502); // may pass: try again next time
  await env.DB.batch([env.DB.prepare("UPDATE channels SET problem = ?, updated_at = ? WHERE id = ?").bind(ENDED, now(), c.id), env.DB.prepare("UPDATE shows SET yt_problem = ? WHERE channel = ?").bind(ENDED, c.id)]);
  return json({ problem: ENDED });
}

// ---------- team side ----------

export async function handleChannelPages(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url), path = url.pathname;
  if (path !== "/channels" && !path.startsWith("/channels/")) return null;
  if (request.method === "GET" && path === "/channels") return list(env, url);
  if (request.method === "GET" && path === "/channels/connect") return toGoogle(env, url);
  if (request.method === "GET" && path === "/channels/callback") return fromGoogle(request, env, url, who);
  const off = /^\/channels\/([A-Za-z0-9_-]{5,60})\/disconnect$/.exec(path);
  if (request.method === "POST" && off) return disconnect(env, off[1]);
  if (request.method === "POST" && path === "/channels/use") return use(request, env);
  return redirect("/channels");
}

async function list(env: Env, url: URL): Promise<Response> {
  const [chans, shows] = await env.DB.batch([
    env.DB.prepare("SELECT id, title, handle, problem, created_by FROM channels ORDER BY title"),
    env.DB.prepare("SELECT s.slug, s.name, s.channel, s.yt_channel, (SELECT COUNT(*) FROM posts p WHERE p.show = s.slug AND p.status = 'scheduled') AS planned FROM shows s WHERE s.kind = 'series' ORDER BY s.name"),
  ]);
  const cs = chans.results as unknown as ChannelRow[], ss = shows.results as any[], on = channelsOn(env);
  const connect = (label: string) => `<a class="btn main" href="/channels/connect">${label}</a>`;
  const card = (c: ChannelRow) => {
    const mine = ss.filter((s) => s.channel === c.id).map((s) => s.name);
    return `<div class="card"><h3>${esc(c.title)}</h3><small>${esc(c.handle || "YouTube channel")}</small> <span class="chip ${c.problem ? "failed" : "approved"}">${c.problem ? "Needs connecting again" : "Connected"}</span>
      <p>${mine.length ? `Posts ${esc(mine.join(", "))}` : "No show posts here yet"}</p>${c.problem ? `<p class="bad">${esc(c.problem)}</p>` : ""}
      <details><summary>Disconnect</summary><p class="muted">Its shows stop posting. Videos already on YouTube stay there.</p>${form(`/channels/${c.id}/disconnect`, "Disconnect this channel", "no")}</details></div>`;
  };
  const row = (s: any) => `<form method="post" action="/channels/use" class="card"><input type="hidden" name="show" value="${esc(s.slug)}"><label style="margin-top:0">${esc(s.name)} posts to
      <select name="channel"><option value="">${s.yt_channel && !s.channel ? `${esc(s.yt_channel)} (connected on the PC)` : "No channel"}</option>${cs.map((c) => `<option value="${esc(c.id)}"${c.id === s.channel ? " selected" : ""}>${esc(c.title)}</option>`).join("")}</select></label>
      ${s.planned && !s.channel ? `<p><small>${count(s.planned, "approved video")} on the schedule will go public at their times once you choose a channel. <a href="/calendar">See them</a></small></p>` : ""}<button>Save</button></form>`;
  const setup = `<div class="card"><h3>One setup first</h3><p>Google needs to know this dashboard before any channel can be connected. It is done once, for all channels.</p>
    <ol><li>In the <a href="https://console.cloud.google.com/auth/clients" rel="noreferrer">Google Cloud console</a>, create a client of the type <b>Web application</b>.</li><li>Under <b>Authorised redirect URIs</b>, add this address exactly:<br><code class="pre">${esc(url.origin)}/channels/callback</code></li>
    <li>Add the client's ID and secret to the dashboard's own settings at Cloudflare, as <b>YOUTUBE_CLIENT_ID</b> and <b>YOUTUBE_CLIENT_SECRET</b>. Never send the secret in a chat.</li></ol>${secretOk(env) ? "" : `<p class="bad">SESSION_SECRET is missing or too short, so permissions can't be stored safely.</p>`}</div>`;
  return page("YouTube channels", "/channels", `<p class="lead">Connect as many channels as you like, then choose where each show posts. Two shows can share one.</p>
    ${on ? `<p>${connect(cs.length ? "Connect another channel" : "Connect a channel")}</p><p class="muted"><small>Google asks which channel to use, so connect them one at a time. Allow every permission it asks for.</small></p>` : setup}
    ${cs.length ? `<h2>Connected</h2><div class="grid">${cs.map(card).join("")}</div>` : ""}
    <h2>Where each show posts</h2>${ss.length ? (cs.length ? `<div class="grid">${ss.map(row).join("")}</div>` : `<p class="muted">Connect a channel first. ${count(ss.length, "show")} can then be pointed at it.</p>`) : `<p class="muted">No shows yet.</p>`}
    <p class="muted">Explainers are still uploaded by hand after you approve them.</p>`, { msg: url.searchParams.get("msg") ?? "" });
}

const cookie = (url: URL, value: string, age: number) => `${COOKIE}=${value}; Path=/channels; Max-Age=${age}; HttpOnly; SameSite=Lax${url.protocol === "https:" ? "; Secure" : ""}`;

function toGoogle(env: Env, url: URL): Response {
  if (!channelsOn(env)) return redirect("/channels", "Set up the Google side first.");
  const state = b64(crypto.getRandomValues(new Uint8Array(24))).replace(/[^A-Za-z0-9]/g, "x");
  const to = new URL("https://accounts.google.com/o/oauth2/v2/auth");
  to.search = new URLSearchParams({ client_id: env.YOUTUBE_CLIENT_ID!, redirect_uri: `${url.origin}/channels/callback`, response_type: "code", scope: SCOPES.join(" "), access_type: "offline", prompt: "consent select_account", state }).toString();
  return new Response(null, { status: 303, headers: { location: to.toString(), "set-cookie": cookie(url, state, 900), "cache-control": "no-store" } });
}

async function fromGoogle(request: Request, env: Env, url: URL, who: string): Promise<Response> {
  const end = (msg: string) => { const r = redirect("/channels", msg); r.headers.append("set-cookie", cookie(url, "", 0)); return r; };
  const state = url.searchParams.get("state") ?? "", code = url.searchParams.get("code") ?? "";
  const mine = new RegExp(`(?:^|;\\s*)${COOKIE}=([A-Za-z0-9]{20,60})(?:;|$)`).exec(request.headers.get("cookie") ?? "")?.[1];
  if (!channelsOn(env) || !mine || mine !== state) return end("That sign-in had run out or came from somewhere else. Try again.");
  if (!code) return end("Google's page was closed before it was finished. No channel was connected.");
  try {
    const res = await ask(env, { grant_type: "authorization_code", code, redirect_uri: `${url.origin}/channels/callback` });
    const t: any = await res.json();
    if (!res.ok || !t.access_token) return end("Google refused the sign-in. Try again, and check the setup if it keeps happening.");
    const given = String(t.scope ?? "").split(" ");
    if (SCOPES.some((s) => !given.includes(s))) return end("Not connected: a permission was left unticked on Google's page. Try again and allow all of them.");
    if (!t.refresh_token) return end("Google gave no lasting permission. Remove the app in your Google account's connections, then try again.");
    const ch: any = await (await fetch("https://www.googleapis.com/youtube/v3/channels?part=snippet&mine=true", { headers: { authorization: `Bearer ${t.access_token}` } })).json();
    const c = ch?.items?.[0];
    if (!c?.id || !/^[A-Za-z0-9_-]{5,60}$/.test(c.id)) return end("That Google account has no YouTube channel, or YouTube refused to name it.");
    const title = String(c.snippet?.title || "Channel").slice(0, 100), at = now();
    await env.DB.batch([
      env.DB.prepare(`INSERT INTO channels (id, title, handle, token, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET title = excluded.title, handle = excluded.handle, token = excluded.token, problem = '', updated_at = excluded.updated_at`)
        .bind(c.id, title, String(c.snippet?.customUrl ?? "").slice(0, 100), await lock(env, c.id, t.refresh_token), by(who), at, at),
      env.DB.prepare("UPDATE shows SET yt_channel = ?, yt_problem = '' WHERE channel = ?").bind(title, c.id),
    ]);
    return end(`${title} is connected. Now choose which shows post to it.`);
  } catch { return end("Google could not be reached. Try again in a minute."); }
}

async function disconnect(env: Env, id: string): Promise<Response> {
  await env.DB.batch([env.DB.prepare("UPDATE shows SET channel = '', yt_channel = '', yt_problem = '' WHERE channel = ?").bind(id), env.DB.prepare("DELETE FROM channels WHERE id = ?").bind(id)]);
  return redirect("/channels", "Disconnected. To take back Google's permission as well, remove the app in your Google account's connections.");
}

async function use(request: Request, env: Env): Promise<Response> {
  let f = new FormData();
  try { f = await request.formData(); } catch { /* handled below */ }
  const show = String(f.get("show") ?? ""), id = String(f.get("channel") ?? "");
  const [s, c] = await Promise.all([env.DB.prepare("SELECT name, channel FROM shows WHERE slug = ? AND kind = 'series'").bind(show).first<{ name: string; channel: string }>(), env.DB.prepare("SELECT title, problem FROM channels WHERE id = ?").bind(id).first<{ title: string; problem: string }>()]);
  if (!s || (id && !c)) return redirect("/channels", "That show or channel is not here.");
  if (!id) {
    if (s.channel) await env.DB.prepare("UPDATE shows SET channel = '', yt_channel = '', yt_problem = '' WHERE slug = ?").bind(show).run();
    return redirect("/channels", s.channel ? `${s.name} doesn't post anywhere now.` : "Nothing changed.");
  }
  await env.DB.prepare("UPDATE shows SET channel = ?, yt_channel = ?, yt_problem = ? WHERE slug = ?").bind(id, c!.title, c!.problem, show).run();
  return redirect("/channels", `${s.name} now posts to ${c!.title}. Approved videos go out at their times.`);
}
