// "Ink & Bone": one look for every page of the dashboard. Fine single-weight lines, dotwork and
// ornament in the spirit of fine-line tattoo flash (original drawings, generated here in code),
// on bone paper with a rickshaw-paint accent palette. Pure CSS and inline SVG: no fonts, scripts
// or images are fetched, so the pages keep their strict content-security policy.

const r = (n: number) => Math.round(n * 100) / 100;
const polar = (cx: number, cy: number, rad: number, deg: number) => {
  const a = ((deg - 90) * Math.PI) / 180;
  return [r(cx + rad * Math.cos(a)), r(cy + rad * Math.sin(a))];
};
const svgUrl = (svg: string) => `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;

/** The emblem: a sun-wheel of rays and dots around an open eye, crescents above and below, sprigs either side. */
export function emblem(size = 150): string {
  const c = 120;
  let rays = "";
  for (let i = 0; i < 48; i++) {
    const long = i % 2 === 0;
    const [x1, y1] = polar(c, c, 62, i * 7.5);
    const [x2, y2] = polar(c, c, long ? 92 : 80, i * 7.5);
    rays += `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}"/>`;
  }
  let dots = "";
  for (let i = 0; i < 72; i++) {
    const [x, y] = polar(c, c, 100, i * 5);
    dots += `<circle cx="${x}" cy="${y}" r="${i % 6 === 0 ? 1.6 : 0.8}" class="f"/>`;
  }
  let petals = "";
  for (let i = 0; i < 12; i++) {
    const [x1, y1] = polar(c, c, 40, i * 30 - 12);
    const [x2, y2] = polar(c, c, 58, i * 30);
    const [x3, y3] = polar(c, c, 40, i * 30 + 12);
    petals += `<path d="M${x1} ${y1} Q${x2} ${y2} ${x3} ${y3}"/>`;
  }
  const sprig = (flip: number) => {
    let s = `<path d="M${c + flip * 108} ${c + 6} C${c + flip * 130} ${c - 30} ${c + flip * 128} ${c - 70} ${c + flip * 112} ${c - 100}"/>`;
    for (let i = 0; i < 6; i++) {
      const y = c - 6 - i * 16;
      const x = c + flip * (114 + Math.sin(i / 2) * 9);
      s += `<path d="M${r(x)} ${y} q${flip * 16} -4 ${flip * 20} -16 q${-flip * 14} 0 ${-flip * 20} 16z"/>`;
      s += `<path d="M${r(x)} ${y} q${-flip * 14} -6 ${-flip * 14} -18 q${flip * 10} 4 ${flip * 14} 18z"/>`;
    }
    return s;
  };
  return `<svg class="emblem" width="${size}" height="${size}" viewBox="-20 -20 280 280" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="0.9" stroke-linecap="round">
<circle cx="${c}" cy="${c}" r="108"/><circle cx="${c}" cy="${c}" r="104" stroke-dasharray="1 3"/><circle cx="${c}" cy="${c}" r="94"/>
<circle cx="${c}" cy="${c}" r="60"/>${rays}${dots}${petals}<circle cx="${c}" cy="${c}" r="34"/>
<path d="M${c - 30} ${c} Q${c} ${c - 24} ${c + 30} ${c} Q${c} ${c + 24} ${c - 30} ${c}Z"/><circle cx="${c}" cy="${c}" r="10"/>
<circle cx="${c}" cy="${c}" r="4" class="f accent"/><path d="M${c - 26} ${c - 6} q26 -26 52 0" stroke-dasharray="0.5 3"/>
<path d="M${c - 14} ${c - 128} a16 16 0 1 0 28 0 a12 12 0 1 1 -28 0z"/><path d="M${c - 14} ${c + 128} a16 16 0 1 1 28 0 a12 12 0 1 0 -28 0z"/>
${sprig(1)}${sprig(-1)}</svg>`;
}

const INK = "#1b1611";
const corner = svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="34" height="34" viewBox="0 0 34 34" fill="none" stroke="${INK}" stroke-width="0.9" stroke-linecap="round">
<path d="M2 32 V14 C2 7 7 2 14 2 H32"/><path d="M6 32 V16 C6 10 10 6 16 6 H32"/><path d="M11 18 c0 -4 3 -7 7 -7 c3 0 5 2 5 5 c0 2 -2 4 -4 4 c-2 0 -3 -1 -3 -3"/>
<circle cx="2" cy="2" r="1.4" fill="${INK}"/><circle cx="26" cy="11" r="0.8" fill="${INK}"/><circle cx="11" cy="26" r="0.8" fill="${INK}"/></svg>`);
const flourish = svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="120" height="14" viewBox="0 0 120 14" fill="none" stroke="${INK}" stroke-width="0.9" stroke-linecap="round">
<path d="M0 7 H70"/><path d="M70 7 c8 -8 16 -8 20 0 c4 8 12 8 20 0"/><path d="M84 7 l6 -5 l6 5 l-6 5z"/><circle cx="116" cy="7" r="2" fill="${INK}"/>
<circle cx="20" cy="3" r="0.7" fill="${INK}"/><circle cx="40" cy="11" r="0.7" fill="${INK}"/><circle cx="58" cy="3" r="0.7" fill="${INK}"/></svg>`);
const vine = svgUrl(`<svg xmlns="http://www.w3.org/2000/svg" width="64" height="22" viewBox="0 0 64 22" fill="none" stroke="${INK}" stroke-width="0.8" stroke-linecap="round" opacity="0.55">
<path d="M0 11 C10 2 22 2 32 11 S54 20 64 11"/><path d="M16 6 q4 -6 10 -4 q-4 5 -10 4z"/><path d="M48 16 q-4 6 -10 4 q4 -5 10 -4z"/><circle cx="32" cy="11" r="1.2" fill="${INK}"/></svg>`);

export const THEME_CSS = `
:root{--paper:#efe5cf;--paper2:#e6d9bd;--ink:${INK};--soft:#5b4f42;--red:#b8321c;--teal:#1d5a52;--gold:#c98d17;--rose:#b5547a;--line:1px solid var(--ink)}
*{box-sizing:border-box}
html{background:var(--paper)}
body{margin:0 auto;max-width:780px;padding:0 14px 72px;color:var(--ink);font:16px/1.55 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
background:radial-gradient(circle at 1px 1px,rgba(27,22,17,.16) .8px,transparent 1.2px) 0 0/14px 14px,linear-gradient(var(--paper),var(--paper2));min-height:100vh}
a{color:var(--teal);text-decoration-thickness:1px;text-underline-offset:3px}a:hover{color:var(--red)}
.mast{text-align:center;padding:22px 0 6px;position:relative}
.top{display:flex;align-items:center;justify-content:center;gap:10px;padding:12px 0 6px;color:var(--ink);text-decoration:none}.top:hover{color:var(--ink)}
.top .emblem .f{fill:currentColor;stroke:none}.top .emblem .accent{fill:var(--red)}.top .word{font-size:22px;letter-spacing:.3em;line-height:1}
.mast .emblem{display:block;margin:0 auto;color:var(--ink)}.mast .emblem .f{fill:currentColor;stroke:none}.mast .emblem .accent{fill:var(--red)}
.mast .word{font-size:clamp(30px,8vw,52px);letter-spacing:.32em;margin:6px 0 0 .32em;font-weight:400;line-height:1}
.mast .tag{font:italic 13px/1.4 inherit;letter-spacing:.24em;text-transform:uppercase;color:var(--soft);margin:6px 0 0}
.mast::after{content:"";display:block;height:22px;margin:12px auto 0;background:${vine} repeat-x center/64px 22px;max-width:100%}
nav{display:flex;flex-wrap:wrap;justify-content:center;gap:8px;margin:6px 0 16px}
nav a{color:var(--ink);text-decoration:none;font-size:12px;letter-spacing:.18em;text-transform:uppercase;padding:7px 14px 6px;border:var(--line);
border-radius:999px;background:var(--paper);box-shadow:2px 2px 0 var(--ink);transition:transform .12s,box-shadow .12s}
nav a:hover,nav a.on{background:var(--ink);color:var(--paper);transform:translate(2px,2px);box-shadow:0 0 0 var(--ink)}
h1{font-weight:400;font-size:clamp(26px,6vw,38px);letter-spacing:.06em;text-align:center;margin:6px 0 4px}
h1::after{content:"";display:block;height:14px;margin:10px auto 0;width:240px;background:${flourish} no-repeat left/120px 14px,${flourish} no-repeat right/120px 14px;transform:scaleX(1)}
h2{font-weight:400;font-size:13px;letter-spacing:.3em;text-transform:uppercase;display:flex;align-items:center;gap:12px;margin:34px 0 12px}
h2::before,h2::after{content:"";flex:1;height:14px;background:${flourish} no-repeat right/120px 14px}
h2::after{transform:scaleX(-1)}
.card{position:relative;margin:18px 0;padding:22px 24px 20px 30px;background:rgba(255,252,243,.72);border:var(--line);outline:1px solid var(--ink);outline-offset:-6px;border-radius:2px}
.card::before,.card::after{content:"";position:absolute;width:34px;height:34px;background:${corner} no-repeat;pointer-events:none}
.card::before{top:-1px;left:-1px}.card::after{bottom:-1px;right:-1px;transform:rotate(180deg)}
.card>a:first-child,.card>b:first-child{font-size:1.12em}
.msg{margin:14px 0;padding:10px 16px;border:var(--line);border-left:6px double var(--teal);background:rgba(29,90,82,.08);font-style:italic}
.bad{color:var(--red)}.ok{color:var(--teal)}small,.muted{color:var(--soft)}
ul{padding-left:1.2em}li::marker{content:"✦  ";color:var(--red);font-size:.8em}
button{font:12px/1 system-ui,sans-serif;letter-spacing:.16em;text-transform:uppercase;padding:11px 18px;margin:6px 8px 6px 0;color:var(--ink);background:var(--paper);
border:var(--line);border-radius:2px;box-shadow:3px 3px 0 var(--ink);cursor:pointer;transition:transform .12s,box-shadow .12s,background .12s}
button:hover{background:var(--gold)}button:active{transform:translate(3px,3px);box-shadow:none}
form[action$="/approve"] button,form[action$="/next"] button,form[action$="/now"] button{background:var(--teal);color:var(--paper)}
form[action$="/reject"] button{background:var(--red);color:var(--paper)}
label{display:block;font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:var(--soft);margin-top:10px}
input[type=text],input[type=number],input[type=password],textarea,select{display:block;width:100%;font:16px/1.4 inherit;font-family:inherit;color:var(--ink);padding:9px 10px;margin:5px 0 8px;
background:rgba(255,252,243,.85);border:0;border-bottom:var(--line);outline:1px dashed transparent;text-transform:none;letter-spacing:0}
input:focus,textarea:focus,select:focus{outline:1px dashed var(--ink);outline-offset:3px}
textarea{min-height:5.5em;resize:vertical}
video{display:block;width:100%;max-height:62vh;background:var(--ink);border:var(--line);outline:1px solid var(--ink);outline-offset:4px;margin:12px 0}
pre{white-space:pre-wrap;font:12.5px/1.5 ui-monospace,Consolas,monospace;background:rgba(255,252,243,.8);padding:14px;border:1px dashed var(--ink);max-height:52vh;overflow:auto}
.chip{display:inline-block;font:11px/1 system-ui,sans-serif;letter-spacing:.16em;text-transform:uppercase;padding:5px 10px;border:var(--line);border-radius:999px;margin-left:6px;vertical-align:2px}
.chip.running{background:var(--gold)}.chip.waiting{background:var(--paper2)}.chip.stopped,.chip.failed,.chip.rejected{background:var(--red);color:var(--paper)}
.chip.awaiting_approval{background:var(--rose);color:var(--paper)}.chip.approved{background:var(--teal);color:var(--paper)}
.steps{display:flex;align-items:flex-start;margin:16px 0 6px;padding:0}
.steps span{flex:1;position:relative;text-align:center;font:10.5px/1.3 system-ui,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:var(--soft);padding-top:22px}
.steps span::before{content:"";position:absolute;top:6px;left:50%;width:12px;height:12px;margin-left:-6px;border:var(--line);border-radius:50%;background:var(--paper);z-index:1}
.steps span::after{content:"";position:absolute;top:12px;left:-50%;width:100%;border-top:1px dashed var(--ink)}
.steps span:first-child::after{display:none}
.steps .past{color:var(--ink)}.steps .past::before{background:var(--ink)}.steps .past::after{border-top-style:solid}
.steps .now{color:var(--red);font-weight:600}.steps .now::before{background:var(--red);box-shadow:0 0 0 4px var(--paper),0 0 0 5px var(--red);animation:pulse 2.4s ease-in-out infinite}
@keyframes pulse{50%{box-shadow:0 0 0 6px var(--paper),0 0 0 7px var(--red)}}
.shelf{display:flex;flex-wrap:wrap;justify-content:center;gap:4px 14px;margin:-4px 0 14px;font-size:13px;letter-spacing:.08em}
.shelf a{color:var(--soft);text-decoration:none;border-bottom:1px dashed transparent}.shelf a.on,.shelf a:hover{color:var(--ink);border-bottom-color:var(--ink)}
.choose{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:8px 0 14px}
.choose label{margin:0;cursor:pointer}.choose input{position:absolute;opacity:0}
.choose .card{margin:0;text-align:center;text-transform:none;letter-spacing:0;color:var(--ink);font-size:15px;min-height:118px;transition:background .15s,transform .15s}
.choose .card b{display:block;font-size:20px;letter-spacing:.08em;margin-bottom:4px}
.choose input:checked+.card{background:var(--ink);color:var(--paper);transform:translate(2px,2px)}
.choose input:focus-visible+.card{outline:2px dashed var(--red);outline-offset:4px}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:0 10px}.row form{margin:0}
.big{width:100%;font-size:14px;padding:15px;background:var(--red);color:var(--paper)}
.shelfgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:12px}
.showcard{display:flex;flex-direction:column;align-items:center;gap:6px;margin:0;text-align:center;color:var(--ink);text-decoration:none;min-height:120px;justify-content:center}
.showcard img{height:150px;max-width:100%;object-fit:contain}.showcard.add{border-style:dashed;outline-style:dashed;color:var(--soft)}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(110px,1fr));gap:12px}.gallery.wide{grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
.gallery figure{margin:0;text-align:center;font-size:12px;letter-spacing:.1em;text-transform:uppercase;color:var(--soft)}
.gallery img{width:100%;height:200px;object-fit:contain;border-bottom:1px solid var(--ink)}.gallery.wide img{height:auto;object-fit:cover;border:var(--line)}
.epcard{display:block;color:var(--ink);text-decoration:none}.epcard:hover{background:rgba(201,141,23,.12)}
.comment{border-left:2px solid var(--ink);padding:2px 0 2px 12px;margin:12px 0}.comment p{margin:4px 0 0}
.idea p{margin:6px 0}
.pc{text-align:center;padding:10px 14px;border:var(--line);margin:0 0 8px;letter-spacing:.04em}.pc.on{color:var(--soft)}.pc.off{border-color:#b8432b;color:#b8432b;font-weight:600}
.pill{display:inline-block;margin:4px;padding:6px 12px;border:var(--line);border-radius:999px;color:var(--ink);text-decoration:none}.center{text-align:center}
button.go{background:var(--ink);color:var(--paper)}
.strip{display:grid;grid-template-columns:1fr 1.4fr auto;gap:14px;align-items:center}@media(max-width:560px){.strip{grid-template-columns:1fr}}
.slot{display:grid;grid-template-columns:1.3fr 1fr 1.2fr;gap:8px;margin:6px 0}.glyph{font-size:44px;line-height:1.4}
.short{display:grid;grid-template-columns:200px 1fr;gap:18px}.short video,.short img{width:100%;aspect-ratio:9/16;background:#000}@media(max-width:560px){.short{grid-template-columns:1fr}.short video,.short img{max-width:240px;display:block;margin:auto}}
@media(max-width:560px){nav{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}nav a{text-align:center;padding:11px 2px 10px;font-size:11px;letter-spacing:.04em}
.card{margin:14px 0;padding:18px 18px 16px 22px}h2{margin:26px 0 10px;letter-spacing:.2em}h2::before,h2::after{min-width:24px}}
details{margin:14px 0}summary{cursor:pointer;padding:10px 0;font-size:13px;letter-spacing:.2em;text-transform:uppercase;color:var(--soft)}
.foot{margin-top:48px;text-align:center;font-size:12px;letter-spacing:.3em;text-transform:uppercase;color:var(--soft)}
.foot::before{content:"";display:block;height:22px;margin-bottom:8px;background:${vine} repeat-x center/64px 22px}
.gate{max-width:380px;margin:0 auto}
@media (prefers-color-scheme:dark){
:root{--paper:#16120e;--paper2:#0f0c09;--ink:#ecdfc4;--soft:#b5a68c;--teal:#59b3a5;--red:#ec6a4c;--gold:#e1ab3c;--rose:#e083a8}
body{background:radial-gradient(circle at 1px 1px,rgba(236,223,196,.13) .8px,transparent 1.2px) 0 0/14px 14px,linear-gradient(var(--paper),var(--paper2))}
.card,pre,input[type=text],input[type=number],input[type=password],textarea,select{background:rgba(32,26,20,.82)}
.card::before,.card::after,h1::after,h2::before,h2::after,.mast::after,.foot::before{filter:invert(.92)}
.msg{background:rgba(89,179,165,.1)}button:hover{color:#16120e}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
`;

const NAV: [string, string][] = [["/", "Today"], ["/new", "✦ New"], ["/projects", "Projects"], ["/calendar", "Calendar"], ["/library", "Library"], ["/team", "Team"], ["/settings", "Settings"]];
const LIBRARY = ["/library", "/episodes", "/videos", "/topics", "/comments"];

/** Masthead and menu; `path` marks the current section. */
export function masthead(path = ""): string {
  const on = (href: string) => (href === "/" ? path === "/" : href === "/library" ? LIBRARY.some((p) => path === p || path.startsWith(p + "/")) : path === href || path.startsWith(href + "/"));
  return `<header><a class="top" href="/">${emblem(46)}<span class="word">AUTOPILOT</span></a></header>
<nav>${NAV.map(([href, label]) => `<a href="${href}"${on(href) ? ' class="on"' : ""}>${label}</a>`).join("")}</nav>`;
}

/** The row of shelves inside Library. */
export function libraryTabs(path: string): string {
  if (path === "/settings") return "";
  const tabs: [string, string][] = [["/library", "Everything"], ["/episodes", "Episodes"], ["/videos", "Explainers"], ["/topics", "Explainer topics"], ["/comments", "Comments"]];
  return `<div class="shelf">${tabs.map(([h, l]) => `<a href="${h}"${h === path ? ' class="on"' : ""}>${l}</a>`).join("")}</div>`;
}

export const FOOT = `<footer class="foot">made by hand, run by machine</footer>`;

export const CSP =
  "default-src 'none'; style-src 'unsafe-inline'; media-src 'self' https:; img-src https: data:; form-action 'self'; base-uri 'none'; frame-ancestors 'none'";
