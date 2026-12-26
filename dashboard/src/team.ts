// Team page: the owner makes an invite link for each collaborator (no password for them to type),
// sees who has used theirs, and can switch any link off. Collaborators can use every other page.
import { Env, now } from "./db";
import { invitesOn, sha256hex, signOut } from "./password";
import { when } from "./posts";
import { esc, page as frame } from "./ui";

const page = (body: string, msg = "", status = 200) => frame("Team", "/team", body, { msg, status });

const newKey = (): string => {
  const b = crypto.getRandomValues(new Uint8Array(24));
  return btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
};

export async function handleTeam(request: Request, env: Env, who: string): Promise<Response | null> {
  const url = new URL(request.url);
  const m = /^\/team(?:\/(invite|revoke))?$/.exec(url.pathname);
  if (!m) return null;
  if (who.startsWith("invite:")) return m[1] ? page(`<p>Only the owner can manage the team.</p>${signOut(who)}`, "", 403) : mine(env, who);
  if (!invitesOn(env)) return page(`<p class="muted">Invite links are not switched on yet (the dashboard needs its SESSION_SECRET).</p>`);
  if (request.method === "POST" && m[1] === "invite") {
    const name = String((await request.formData()).get("name") ?? "").trim().slice(0, 60);
    if (!name) return list(env, who, "Give the person a name first.");
    // work is filed under the name, so two people who can sign in must not share one
    if (/^owner$/i.test(name) || (await env.DB.prepare("SELECT 1 FROM invites WHERE name = ? COLLATE NOCASE AND revoked = 0").bind(name).first())) return list(env, who, "That name is taken. Use another, or switch off the old link first.");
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

const OWN = "Everything runs in one shared project, on the keys of whoever starts it.";
const PERSONAL = ["CLAUDE_CODE_OAUTH_TOKEN", "GEMINI_API_KEY", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_AI_TOKEN"];

/** A teammate's own page: which keys the shared project needs from them. The keys themselves never come here. */
async function mine(env: Env, who: string): Promise<Response> {
  const name = who.slice(7), secrets = env.GITHUB_REPO ? `https://github.com/${env.GITHUB_REPO}/settings/secrets/actions` : "";
  const seen = (await env.DB.prepare("SELECT engine_seen FROM invites WHERE name = ? AND revoked = 0").bind(name).first<{ engine_seen: string }>())?.engine_seen;
  return page(`<p class="lead">${OWN}</p>
    <div class="card"><h3>Your keys</h3><p>${seen ? `Connected. Last used ${esc(when(seen))}, Dhaka time.` : "Not connected yet. Shows and episodes you start wait until your keys are added."}</p>
      <p>Add these to the shared project on GitHub, under exactly these names${secrets ? ` (<a href="${esc(secrets)}">open its secrets page</a>)` : ""}:</p>
      <ul>${PERSONAL.map((k) => `<li><b>${k}_${esc(name.toUpperCase().replace(/[^A-Z0-9]/g, "_"))}</b></li>`).join("")}</ul>
      <p>For the Claude one, run <b>claude setup-token</b> on your computer and sign in to your own Claude.</p>
      <p class="muted">Keys stay on GitHub. They are never sent to this dashboard.</p></div>${signOut(who)}`);
}

async function list(env: Env, who: string, msg: string, fresh = ""): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM invites ORDER BY revoked, id DESC").all<any>()).results;
  const people = rows.map((r) => `<div class="card"><b>${esc(r.name)}</b> ${r.revoked ? `<span class="chip rejected">Off</span>` : `<span class="chip approved">Active</span>`}
    <br><small>Invited ${esc(String(r.created_at).slice(0, 10))} · ${r.last_seen ? `last seen ${esc(when(r.last_seen))}, Dhaka time` : "not opened yet"}<br>Own keys: ${r.engine_seen ? "connected" : "not added yet, so what they start waits"}</small>
    ${r.revoked ? "" : `<form method="post" action="/team/revoke"><input type="hidden" name="id" value="${esc(r.id)}"><button>Switch off</button></form>`}</div>`).join("");
  return page(`<p class="lead">Everyone you invite can watch, comment and approve. Only you can manage this page.</p><p class="msg">${OWN} Give each teammate their own invite link. Anyone who signs in with the password counts as you and uses your keys.</p>${fresh}<h2>Invite someone</h2><form method="post" action="/team/invite"><label>Their name<input type="text" name="name" maxlength="60" placeholder="e.g. Raiyan"></label><button>Make invite link</button></form>
    <h2>People</h2>${people || `<p class="muted">Nobody invited yet.</p>`}${signOut(who)}`, msg);
}
