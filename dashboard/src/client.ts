// The only script in the dashboard, served from /app.js. It keeps a page fresh and shows that a tap was taken; every page also
// works without it. It adds nothing to a page except parts of the same page fetched again from this site.
export const APP_JS = `(() => {
  const main = document.querySelector("main"), every = Number(main && main.dataset.poll) * 1000;
  let busy = false, misses = 0, timer;
  const tick = (text) => document.querySelectorAll(".tick").forEach((t) => { t.hidden = false; t.lastElementChild.textContent = text; });
  const typing = (el) => { const a = document.activeElement; return a && el.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName); };
  const swap = (page) => {
    for (const fresh of page.querySelectorAll("[data-live]")) {
      const old = document.getElementById(fresh.id);
      if (!old || typing(old)) continue;
      if (fresh.dataset.v !== undefined ? old.dataset.v === fresh.dataset.v : old.dataset.html === fresh.innerHTML) continue;
      const open = [...old.querySelectorAll("details")].map((d) => d.open), ricks = [...old.querySelectorAll(".rick")].map((r) => r.style.left);
      old.dataset.html = fresh.innerHTML;
      if (fresh.dataset.v !== undefined) old.dataset.v = fresh.dataset.v;
      old.innerHTML = fresh.innerHTML;
      if (fresh.id === "where") document.querySelectorAll(".msg[role=status]").forEach((m) => m.remove());
      old.querySelectorAll("details").forEach((d, i) => { if (i < open.length) d.open = open[i]; });
      old.querySelectorAll(".rick").forEach((r, i) => { const to = r.style.left; if (ricks[i] && ricks[i] !== to) { r.style.left = ricks[i]; r.getBoundingClientRect(); r.style.left = to; } });
    }
  };
  const read = async (r) => {
    if (!r.ok) throw new Error(r.status);
    const there = new URL(r.url);
    if (there.pathname !== location.pathname) { location.replace(there.pathname + there.search); return null; }
    return new DOMParser().parseFromString(await r.text(), "text/html");
  };
  const look = async () => {
    clearTimeout(timer);
    if (!every || document.hidden) return;
    if (!busy) {
      busy = true;
      try { const p = await read(await fetch(location.pathname, { cache: "no-store" })); if (p) { swap(p); const m = p.querySelector("main"); if (m && !m.dataset.poll) { tick("Up to date"); busy = false; return; } } misses = 0; tick("This page updates by itself"); }
      catch { misses++; tick("Can't reach the dashboard. Trying again."); }
      busy = false;
    }
    timer = setTimeout(look, every * Math.min(6, 1 + misses));
  };
  document.querySelectorAll("[data-live]").forEach((el) => { el.dataset.html = el.innerHTML; });
  if (every) { tick("This page updates by itself"); timer = setTimeout(look, every); document.addEventListener("visibilitychange", look); }
  if (new URLSearchParams(location.search).has("msg")) { const u = new URL(location.href); u.searchParams.delete("msg"); history.replaceState(null, "", u); }
  document.addEventListener("submit", async (e) => {
    const form = e.target, button = form.querySelector("button:not([type=button])");
    if (form.dataset.sent) { e.preventDefault(); return; }
    form.dataset.sent = "1";
    const label = button && button.innerHTML;
    const done = () => { delete form.dataset.sent; if (button) { button.disabled = false; button.innerHTML = label; } };
    if (button) setTimeout(() => { if (form.dataset.sent) { button.disabled = true; button.textContent = "One moment"; } });
    if (form.dataset.stay === undefined) { setTimeout(done, 15000); return; }
    e.preventDefault();
    let note = form.querySelector(".sendnote");
    if (!note) { note = document.createElement("p"); note.className = "sendnote bad"; note.setAttribute("role", "status"); form.append(note); }
    note.textContent = "";
    try {
      const p = await read(await fetch(form.getAttribute("action"), { method: "POST", body: new URLSearchParams(new FormData(form)) }));
      if (p) { form.reset(); if (document.activeElement) document.activeElement.blur(); swap(p); const said = document.querySelector("#talk .say:last-child"); if (said) said.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
    } catch { note.textContent = "That did not send. Check your connection and try again."; }
    done();
  });
  addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
})();`;

export const appJs = (): Response =>
  new Response(APP_JS, { headers: { "content-type": "text/javascript; charset=utf-8", "cache-control": "no-cache", "x-content-type-options": "nosniff" } });
