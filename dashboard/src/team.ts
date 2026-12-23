// Team page: the owner makes an invite link for each collaborator (no password for them to type),
// sees who has used theirs, and can switch any link off. Collaborators can use every other page.
import { Env, now } from "./db";
import { esc } from "./pages";
import { invitesOn, sha256hex, signOut } from "./password";
import { when } from "./posts";
import { CSP, FOOT, masthead, THEME_CSS } from "./theme";

const page = (body: string, msg = "", status = 200) =>
  new Response(`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Team</title><style>${THEME_CSS}</style></head><body>
${masthead("/team")}${msg ? `<p class="msg">${esc(msg)}</p>` : ""}<h1>Team</h1>${body}${FOOT}</body></html>`,
  { status, headers: { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" } });

const newKey = (): string => {
  const b = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

export async function handleTeam(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/team(?:\/(invite|revoke))?$/.exec(url.pathname);
  if (!m) return null;
  if (who.startsWith("invite:")) return page(`<p>Only the owner can manage the team.</p>${signOut(who)}`, "", 403);
  if (!invitesOn(env)) return page(`<p class="muted">Invite links are not switched on yet (the dashboard needs its SESSION_SECRET).</p>`);
  if (request.method === "POST" && m[1] === "invite") {
    const name = String((await request.formData()).get("name") ?? "").trim().slice(0, 60);
    if (!name) return list(env, who, "Give the person a name first.");
    const key = newKey();
    await env.DB.prepare("INSERT INTO invites (name, key_hash, created_at) VALUES (?, ?, ?)").bind(name, await sha256hex(key), now()).run();
    const link = `${url.origin}/join/${key}`;
    return list(env, who, "", `<div class="card"><b>Invite link for ${esc(name)}</b><p>Send this to them yourself. It is shown only once; anyone with it can use the dashboard until you switch it off.</p>
      <textarea readonly rows="3">${esc(link)}</textarea></div>`);
  }
  if (request.method === "POST" && m[1] === "revoke") {
    const id = Number((await request.formData()).get("id"));
    await env.DB.prepare("UPDATE invites SET revoked = 1 WHERE id = ?").bind(id).run();
    return list(env, who, "Link switched off. That person is signed out.");
  }
  return list(env, who, url.searchParams.get("msg") ?? "");
}

async function list(env: Env, who: string, msg: string, fresh = ""): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM invites ORDER BY revoked, id DESC").all<any>()).results;
  const people = rows.map((r) => `<div class="card"><b>${esc(r.name)}</b>${r.revoked ? `<span class="chip rejected">off</span>` : `<span class="chip approved">active</span>`}
    <br><small>invited ${esc(String(r.created_at).slice(0, 10))} · ${r.last_seen ? `last seen ${esc(when(r.last_seen))}, Dhaka time` : "not opened yet"}</small>
    ${r.revoked ? "" : `<form method="post" action="/team/revoke"><input type="hidden" name="id" value="${esc(r.id)}"><button>Switch off</button></form>`}</div>`).join("");
  return page(`${fresh}<h2>Invite someone</h2><form method="post" action="/team/invite"><label>Their name<input type="text" name="name" maxlength="60" placeholder="e.g. Raiyan"></label><button>Make invite link</button></form>
    <h2>Collaborators</h2>${people || `<p class="muted">Nobody invited yet.</p>`}${signOut(who)}`, msg);
}
