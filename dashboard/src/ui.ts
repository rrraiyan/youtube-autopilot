// The page frame and the small pieces every page shares.
import { CSP, emblem, icon, masthead, sectionTabs, THEME_CSS } from "./theme";

export const esc = (v: unknown): string =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const HEADERS = { "content-type": "text/html; charset=utf-8", "content-security-policy": CSP, "x-content-type-options": "nosniff", "cache-control": "no-store" };
const doc = (title: string, inner: string, script = false) => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>${esc(title)}</title><style>${THEME_CSS}</style>${script ? '<script src="/app.js" defer></script>' : ""}</head><body>${inner}</body></html>`;

export interface PageOptions { msg?: string; status?: number; heading?: boolean; back?: [string, string]; poll?: number }

/** A part of a page that is refreshed by itself on pages with `poll`. With `v`, only when `v` changes (players, forms). */
export const live = (id: string, html: string, v?: string): string => `<div id="${id}" data-live${v === undefined ? "" : ` data-v="${esc(v)}"`}>${html}</div>`;

/** A whole page. `poll`: look for changes every so many seconds. `path` marks the menu; `heading: false` leaves the h1 to the body. */
export function page(title: string, path: string, body: string, o: PageOptions = {}): Response {
  const back = o.back ? `<a class="back" href="${esc(o.back[0])}">‹ ${esc(o.back[1])}</a>` : "";
  return new Response(doc(title, `${masthead(path)}<main${o.poll ? ` data-poll="${o.poll}"` : ""}>${o.msg ? `<p class="msg" role="status">${esc(o.msg)}</p>` : ""}${back}${o.heading === false ? "" : `<h1>${esc(title)}</h1>${o.back ? "" : sectionTabs(path)}`}${body}</main>`, true), { status: o.status ?? 200, headers: HEADERS });
}

/** The page outside the dashboard: signing in. `extra` is already safe HTML. */
export const gate = (inner: string, status = 200): Response =>
  new Response(doc("Sign in", `<div class="gate"><div class="hero">${emblem(58)}<h1>Autopilot</h1><p>Make it, watch it, post it.</p></div>${inner}</div>`), { status, headers: HEADERS });

/** A missing page, with the menu, so nobody is stranded on a blank one. */
export const notFound = (back = "/", label = "Go to Home"): Response =>
  page("Not found", "", `<p class="lead">There is nothing at this address.</p><a class="btn main" href="${back}">${esc(label)}</a>`, { status: 404 });

export const redirect = (path: string, msg = "", hash = ""): Response =>
  new Response(null, { status: 303, headers: { location: `${path}${msg ? `${path.includes("?") ? "&" : "?"}msg=${encodeURIComponent(msg)}` : ""}${hash}`, "cache-control": "no-store" } });

export const form = (action: string, label: string, cls = ""): string =>
  `<form method="post" action="${esc(action)}"><button${cls ? ` class="${cls}"` : ""}>${esc(label)}</button></form>`;

/** Who is signed in, as a name to show. */
export const by = (who: string): string => (who.startsWith("invite:") ? who.slice(7) : "owner");

export const count = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;

/** A picture that opens something. Without a picture it shows the mark, so a new show still looks finished. */
export const thumb = (href: string, src: string, label: string, play = false): string =>
  `<a class="thumb" href="${esc(href)}" aria-label="${esc(label)}">${src ? `<img src="${esc(src)}" alt="" loading="lazy">` : play ? "" : `<span class="mark">${emblem(46)}</span>`}${play ? `<span class="play">${icon("play", true)}</span>` : ""}</a>`;

/** A stored data: picture, sent as a file so pages stay light and phones can keep it. */
export function picture(data: string | undefined): Response {
  const m = /^data:(image\/(?:jpeg|png|webp));base64,(.*)$/.exec(data ?? "");
  if (!m) return new Response("Not found", { status: 404 });
  return new Response(Uint8Array.from(atob(m[2]), (c) => c.charCodeAt(0)), { headers: { "content-type": m[1], "cache-control": "private, max-age=600", "x-content-type-options": "nosniff" } });
}
