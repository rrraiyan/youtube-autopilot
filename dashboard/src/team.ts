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
  const m = /^\/team(?:\/(invite|revoke|engine))?$/.exec(url.pathname);
  if (!m) return null;
  if (who.startsWith("invite:")) return m[1] && m[1] !== "engine" ? page(`<p>Only the owner can manage the team.</p>${signOut(who)}`, "", 403) : mine(request, env, who, m[1] === "engine");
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

const OWN = "A show or episode is written by Claude, on the account of whoever starts it.";

/** A teammate's own page: connecting their own engine, so their work never runs on someone else's Claude. */
async function mine(request: Request, env: Env, who: string, change: boolean): Promise<Response> {
  const name = who.slice(7);
  let fresh = "";
  if (change && request.method === "POST") {
    const key = `te_${newKey()}`;
    await env.DB.prepare("UPDATE invites SET engine_hash = ?, engine_seen = '' WHERE name = ? AND revoked = 0").bind(await sha256hex(key), name).run();
    fresh = `<div class="card"><b>Your engine key</b><p>It is shown only once. Put it in your own copy's secrets as ENGINE_TOKEN, and nowhere else.</p><textarea readonly rows="2">${esc(key)}</textarea></div>`;
  }
  const r = await env.DB.prepare("SELECT engine_hash, engine_seen FROM invites WHERE name = ? AND revoked = 0").bind(name).first<{ engine_hash: string; engine_seen: string }>();
  const state = r?.engine_seen ? `Connected. Your engine last checked in ${esc(when(r.engine_seen))}, Dhaka time.` : r?.engine_hash ? "Your key is made. Your engine hasn't checked in yet." : "Not connected. What you start waits here until it is.";
  return page(`<p class="lead">${OWN} Connect yours to make shows and episodes. Watching, commenting, approving and explainers work without it.</p>${fresh}
    <div class="card"><h3>Your own Claude</h3><p>${state}</p><ol><li>On GitHub, fork the project, so you have a copy of your own.</li><li>On your computer, run <b>claude setup-token</b> and sign in to your own Claude. It prints a token for the next step.</li>
      <li>In your copy, open Settings, then Secrets and variables, then Actions. Add <b>CLAUDE_CODE_OAUTH_TOKEN</b> (your token), <b>ENGINE_TOKEN</b> (the key from the button below), <b>DASHBOARD_URL</b> (${esc(new URL(request.url).origin)}) and <b>GEMINI_API_KEY</b> (your own free Google AI key).</li><li>Ask the owner for the five storage values, whose names start with S3_, and add them too.</li>
      <li>Open Actions in your copy, switch workflows on, choose <b>Shows engine</b> and switch it on. It then looks for your work every few hours. Run workflow starts it straight away.</li></ol>
      <p class="muted">Your Claude token stays in your copy on GitHub. It is never sent to this dashboard or to anyone here.</p>
      <form method="post" action="/team/engine"><button${r?.engine_hash ? "" : ' class="main"'}>${r?.engine_hash ? "Make a new key (the old one stops working)" : "Make my engine key"}</button></form></div>${signOut(who)}`);
}

async function list(env: Env, who: string, msg: string, fresh = ""): Promise<Response> {
  const rows = (await env.DB.prepare("SELECT * FROM invites ORDER BY revoked, id DESC").all<any>()).results;
  const people = rows.map((r) => `<div class="card"><b>${esc(r.name)}</b> ${r.revoked ? `<span class="chip rejected">Off</span>` : `<span class="chip approved">Active</span>`}
    <br><small>Invited ${esc(String(r.created_at).slice(0, 10))} · ${r.last_seen ? `last seen ${esc(when(r.last_seen))}, Dhaka time` : "not opened yet"}<br>Own Claude: ${r.engine_seen ? "connected" : r.engine_hash ? "key made, not used yet" : "not connected, so what they start waits"}</small>
    ${r.revoked ? "" : `<form method="post" action="/team/revoke"><input type="hidden" name="id" value="${esc(r.id)}"><button>Switch off</button></form>`}</div>`).join("");
  return page(`<p class="lead">Everyone you invite can watch, comment and approve. Only you can manage this page.</p><p class="msg">${OWN} Give each teammate their own invite link. Anyone who signs in with the password counts as you and uses your Claude.</p>${fresh}<h2>Invite someone</h2><form method="post" action="/team/invite"><label>Their name<input type="text" name="name" maxlength="60" placeholder="e.g. Raiyan"></label><button>Make invite link</button></form>
    <h2>People</h2>${people || `<p class="muted">Nobody invited yet.</p>`}${signOut(who)}`, msg);
}
