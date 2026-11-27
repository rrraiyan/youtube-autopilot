# P1 - Template/motion engine for Bengali news reels (research, 2026-11-26)

Legend: VERIFIED = official licence/docs file read, npm registry query, or local test in this sandbox (4 vCPU). REPORTED = web search / third-party / from memory. ESTIMATE = my extrapolation.
Limits of this session: www.remotion.dev, github.com (non-raw), and most doc sites were not reachable; Remotion docs were read from raw.githubusercontent.com (remotion repo, main branch). Revideo/Motion Canvas docs and Adobe terms were not read first-hand.

## 0. Recommendation (short)
(a) 4-6 week pilot: HTML/CSS + GSAP (paused timeline, seek per frame) rendered by Chromium (Playwright/CDP), piped to FFmpeg; 2 publisher templates. Decide Remotion vs own thin harness at week 1 (see below). Keep the current Python+FFmpeg path as fallback.
(b) Production: Remotion (React templates, Company licence "Automators" = $0.01/render, $100/month minimum) if the team wants an off-the-shelf renderer/Studio; otherwise own HTML+GSAP+Playwright harness (no licence fee, more code to own). Both rely on Chromium/HarfBuzz, so Bengali shaping is correct. Do NOT choose Lottie or After Effects/nexrender as primary: Bengali text and Adobe licensing are the blockers.
Per-reel compute: ~1.5-3 min wall on 4 vCPU, i.e. ~$0.01-0.03 at Modal-class CPU prices (ESTIMATE). Fits the 3-5 min breaking-news target only if TTS/asset fetch run in parallel with render and templates avoid heavy blur/shadows.

## 1. Local tests (VERIFIED)
1. Bengali in headless Chromium (Playwright, Noto Sans Bengali Bold woff2 from @fontsource 5.3.0 via @font-face): "বাংলাদেশের অর্থনীতি ক্ষেত্রে স্বাস্থ্য" rendered correctly: conjuncts (র্থ, ক্ষ্র/ক্ষে, স্থ্য, স্বা), reph, pre-base vowel ি/ে reordering all right. Highlighting one word with an inline `<span>` background (word-highlight caption) kept shaping intact. Screenshot: scratchpad/p1/bn.png. Pillow has RAQM here (features.check('raqm') True).
2. Frame-capture speed (4 vCPU, software rendering, 1080x1920, one photo with scale/pan transform + shadowed card with Bengali text, GSAP timeline paused and seeked per frame, Playwright screenshot):
   - JPEG q90, 1 page: 71.5 ms/frame -> 129 s per 1800 frames (60 s @30fps)
   - JPEG, 2 pages parallel: 53 ms/frame effective -> 96 s; 4 pages: 41 ms -> 74 s
   - PNG, 1 page: 132 ms/frame -> 237 s
   - Re-seeking the same time gives byte-identical screenshots (md5 equal): seek-based capture is deterministic on one machine.
   - FFmpeg libx264 veryfast crf21 encode of 60 s 1080x1920 testsrc2: 17.6 s wall (56 s CPU) on 4 cores.
   Caveats: simple scene; capture and encode compete for the same 4 cores when piped; photo-heavy/blur/box-shadow scenes will be slower; no real Remotion run (npm reachable, but Chrome download not attempted).
3. Gotcha found: `page.evaluate(() => window.tl.time(t))` returns the GSAP timeline (circular) and hangs/crashes the page; wrap in braces.

## 2. Comparison

### Remotion (React + headless Chrome + bundled FFmpeg)
- Licence (VERIFIED, LICENSE.md and license/faq.mdx in repo): free for individuals, for-profit orgs up to 3 employees, non-profits. Company >3 people needs Company Licence. Creators: $25/month per person making videos. Automators (any code calling renderMedia/renderStill/renderMediaOnLambda/CLI render etc.): $0.01 per render, minimum $100/month (i.e. covers 10,000 renders; a publisher-reel engine is an automation, so this applies; developers then need no Creators seat). Enterprise: same rates, $500/month minimum (REPORTED, pricing page). Stills no longer count as renders (since Nov 2026). Free-vs-company is by total headcount of org. Remotion 5.0 will make telemetry mandatory for Automators (VERIFIED, FAQ); monthly reports otherwise.
  Restriction (VERIFIED): letting customers submit arbitrary Remotion projects to your server is not allowed; rendering your own templates with user data is. B2B with your own templates is fine. If a publisher received/ran the template project, headcounts aggregate (agency clause).
  Cost at 1,000-3,000 reels/month: $100/month (the minimum).
- Self-host vs Lambda (VERIFIED, docs): self-hosted by design; Docker example provided (node:22-bookworm-slim + Chrome libs, `npx remotion browser ensure`); glibc >= 2.35; no Alpine. Lambda is in your AWS account, no GPU; Lambda distributes frames across many functions (low latency for long videos) but you pay AWS plus the Remotion licence. Docker on Modal/Cloudflare Containers works in principle (ordinary container; Cloudflare Containers untested here).
- Speed: no official 60 s/1080x1920 benchmark found (REPORTED, search). Docs: GPU effects (box-shadow, blur, gradients, transform) are slow in headless cloud; tune --concurrency with `npx remotion benchmark`; JPEG frames faster than PNG; VP8/9 slow. Architecture equals my test, so ESTIMATE 1.5-4 min per 60 s reel on 4 vCPU (concurrency 3-4); Lambda can cut wall time to <1 min at AWS cost.
- Bengali: Chromium/HarfBuzz, correct (VERIFIED for Chromium; Remotion uses Chrome headless shell). Load font via @font-face/@remotion/google-fonts and wait for delayRender.
- Designer workflow: code (React/CSS). Remotion Studio is for developers; no no-code authoring. Motion designer would hand over AE/Figma; a front-end dev builds templates (parametrised by props/Zod schema).
- Data-driven: strong (inputProps JSON, Zod schemas, calculateMetadata for duration from TTS timings).
- Determinism/regression: frame-addressed rendering (renderStill per frame) makes golden-frame tests easy; same machine/container image gives stable output; cross-machine font/GPU differences need pixel tolerance.
- Maturity: very high. v4.0.547 published 2026-11-24 (VERIFIED, npm), large ecosystem, captions package, Player. Ops: Node + Chrome in image (~1-2 GB), bundling step, memory ~2-4 GB per render.

### Revideo
- MIT (VERIFIED, npm). Original redotvideo repo last pushed Feb 2025 (REPORTED); npm @revideo/core 0.11.0 published 2026-07-10 after alpha builds in July 2026 (VERIFIED); README now points to midrender/revideo, "engine behind Midrender" (VERIFIED, raw README). So: revived by a startup, not community-governed; bus-factor risk.
- Headless render API (renderVideo) in Node using Puppeteer + FFmpeg (REPORTED). Canvas 2D drawing: text via canvas fillText -> Chromium HarfBuzz, so Bengali should shape (ESTIMATE, not tested); text wrapping/measure of Indic clusters may need checking. Generator-based TypeScript scenes; designers cannot author without code. Data-driven via variables. Determinism good (frame-stepped). Speed similar or somewhat faster than DOM capture (canvas), unmeasured. Fewer templates/ecosystem than Remotion. Licence cost $0.

### Motion Canvas
- MIT. Last npm release @motion-canvas/core 3.17.2 on 2024-12-14 (VERIFIED, npm); latest tag 3.17.2, alpha 3.18.0-alpha.0: effectively slow/stalled in 2026. Headless render uses the editor/Chromium via a Vite plugin + `@motion-canvas/ffmpeg`, or the community "motion-canvas-headless" approach (REPORTED); not designed as a server render service (that is why Revideo forked it). Same code-only workflow. Not recommended.

### Lottie (Bodymovin from After Effects)
- Designer workflow: best of the options for motion designers (AE -> JSON) for stingers, logo bugs, lower-third shapes, animated icons, with text placeholders (REPORTED).
- Text/Bengali: Bodymovin offers glyph export (text converted to per-character shape outlines, no runtime shaping) or text-as-data (runtime needs the font; each runtime differs). Lottie "chars" spec stores per-character glyphs (REPORTED, lottie-web wiki "Text", LottieFiles compat doc). Dynamic Bengali headlines need runtime shaping: in lottie-web SVG/canvas renderers the text-data path draws via browser SVG text/canvas (so shaping would likely work, ESTIMATE, not tested), but multi-line wrapping/box text and AE's own authoring of Indic text are weak. rlottie/ThorVG (non-browser renderers) have limited/no text support (REPORTED; ThorVG needs font data loaded manually, Qt lottie lists text as unsupported). I found nothing confirming Bengali conjunct support in Lottie.
- Server rendering: lottie-web in headless Chromium (frame-seek goToAndStop) = same cost as the HTML option; rlottie fast but text-limited. Feature subset only (no AE effects, expressions limited, 3D/track mattes partially).
- Licence: lottie-web MIT (v5.13.0, 2025-05-21, maintenance mode); dotLottie web 0.83.2 published 2026-11-12 (VERIFIED, npm). Cost $0; AE needed only on designer machines (Creative Cloud licence, per designer).
- Recommended role: embed designer-made Lottie as overlay layers (logo animation, stinger, icons) inside the HTML/Remotion engine, with all Bengali text rendered by HTML, not Lottie.

### HTML/CSS + GSAP frames via Playwright, then FFmpeg (own harness)
- Bengali: VERIFIED correct (test above) incl. per-word highlight spans; also `font-feature-settings` and exact web fonts give predictable output.
- Designer workflow: HTML/CSS is the closest "design language" to Figma; a designer comfortable with CSS + GSAP can author, but a no-code path needs a visual layer (Figma/Rive/Lottie export, or Webflow-like tool). Template = HTML + JSON schema + token file (colors, fonts, logo).
- Data-driven: easy (template engine / JS reading JSON). Word-timed captions: set spans' state from TTS word timings in the seek function.
- Speed: VERIFIED 74-129 s capture/60 s reel (simple scene) + ~15-20 s encode; faster options: CDP HeadlessExperimental.beginFrame (deterministic frame control, Linux headless-shell), JPEG instead of PNG, screenshot only changed regions/composite photo motion in FFmpeg (zoompan/overlay) and use Chromium only for text/cards (transparent overlay sequences, or WebM/PNG alpha), which could be 3-5x faster.
- Determinism: VERIFIED byte-identical on repeated seek; pin Chromium version + fonts in container image; golden-frame tests with small tolerance across hosts.
- Licence $0 (GSAP: free for standard use incl. commercial since Webflow acquisition made all plugins free - REPORTED, verify the current GSAP licence before shipping). Ops: you own the harness (frame pipeline, retries, font loading, parallel pages) but it is ~500-1000 lines.

### After Effects + nexrender
- nexrender (open-source Node job runner around aerender) gives the best designer workflow: AE templates with replaceable text/footage layers, data-driven by JSON (REPORTED).
- Bengali: AE needs the South Asian complex-script text engine enabled; not tested; template expressions and per-word caption highlights are awkward.
- Licensing (REPORTED, Adobe community threads): aerender can run in render-only mode (ae_render_only_node.txt) but users report it sometimes demands activation; nexrender's README says no licence needed, but I found no current Adobe terms permitting a commercial hosted render farm; Adobe advises contacting them. Treat as a legal blocker until Adobe confirms in writing. Windows/macOS-centric, heavy images, no Modal/Cloudflare Linux containers (AE is not available on Linux). Speed: AE is slow (often 1-3x real-time for rich comps) on CPU. Not recommended for a server pipeline; fine as designer tool.

### Stay with Python FFmpeg + Pillow/RAQM + ASS
- Bengali: only `shaping=complex` in libass and Pillow RAQM work (from repo tests); text rendered to PNG via Pillow RAQM then overlaid is safe. Pillow here has RAQM (VERIFIED).
- Designer workflow: none; every template is code (filtergraphs). Hard to express rounded cards, easing, shadows, masks, animated charts/maps; motion polish is capped. Fastest and cheapest compute (ESTIMATE 30-60 s per reel for pan/zoom + overlays at 4 vCPU), already in production, no new licence. Regression: deterministic with pinned FFmpeg/fonts.
- Best use: keep as the assembly/mux/audio-mix/loudness stage and fallback, not as the template engine.

## 3. Scorecard (1 = poor, 5 = best)
| Option | Bengali | Designer w/o code | Data-driven | CPU speed | Golden tests | Licence cost | Ops simplicity | Maturity |
|---|---|---|---|---|---|---|---|---|
| Remotion | 5 | 1 | 5 | 3 | 4 | 3 ($100/mo min) | 3 | 5 |
| Revideo | 4* | 1 | 4 | 3-4 | 4 | 5 | 3 | 2 |
| Motion Canvas | 4* | 1 | 3 | 2 | 3 | 5 | 2 | 2 |
| Lottie | 2 | 4 | 3 | 3 (Chromium) | 3 | 5 | 3 | 4 |
| HTML+GSAP+Playwright | 5 | 2 | 5 | 3 | 4 | 5 | 3 | 3 (own code) |
| AE + nexrender | 2* | 5 | 4 | 1 | 3 | 1 (legal) | 1 | 3 |
| Python FFmpeg/Pillow/ASS | 4 (with RAQM) | 1 | 3 | 5 | 5 | 5 | 5 | 5 |
(* not tested)

## 4. Concrete plan
Pilot (4-6 weeks)
- W1: Spike both Remotion and own HTML+GSAP harness on the same 60 s template (photo pan/zoom, headline card, quote card, number card, word-highlight captions from TTS timings, lower third, logo bug, stinger). Measure wall time/RAM on 4 vCPU Modal container, run golden-frame tests; pick one.
- W2-3: Build the template contract: JSON schema (article, photos with focal-point crop, headline, quote, stats, timings), brand token file (fonts, colours, logo, safe zones), 2 publisher templates built by a front-end dev from the motion designer's Figma/AE; designer-made Lottie for stinger and logo bug.
- W4: Integrate: FFmpeg stage for audio mix/music ducking/final encode; parallel TTS+asset prep; job queue; golden-frame CI (pixel tolerance), font checks for Bengali (list of conjunct test strings).
- W5-6: Run 50-100 real articles, measure p50/p95 latency, failure rate, cost; decide on production licence.
Production
- Remotion Automators licence (or own harness), container image with pinned Chrome + Noto Sans Bengali/Hind Siliguri fonts, 4 vCPU workers with autoscaling, per-brand template packages versioned in git with golden frames per brand, FFmpeg for final mux; optional GPU only for WebGL-heavy maps (docs: GPU not available on Lambda). Consider Lambda-style fan-out (chunked frame ranges across containers) if latency target < 3 min is missed.

## 5. Per-reel compute estimate (ESTIMATE; 60 s, 1080x1920, 30 fps = 1800 frames)
- Capture (VERIFIED simple scene): 74 s (4 pages) to 129 s (1 page) CPU-bound; complex scenes ~1.5-2x.
- Encode: ~15-20 s wall (can overlap with capture).
- Overheads (bundle/launch Chrome/assets/audio mix/upload): 15-30 s.
- Total: ~1.5-3 min wall, 4 vCPU, ~4-8 GB RAM => ~400-700 vCPU-seconds.
- Cost at Modal-class pricing (REPORTED from memory, ~$0.047/vCPU-hour and ~$0.008/GiB-hour; verify on modal.com/pricing): about $0.008-0.02 per reel compute (+ $0.01 Remotion licence if used). 3,000 reels/month = ~$25-60 compute + $100 licence minimum. Cold-start/idle and TTS costs excluded.
- Latency: 3-5 min target is achievable for one reel; for bursts, scale containers out (one reel per container). Speedups: overlay-only rendering (photo motion done in FFmpeg), JPEG frames, template budget (no big blurs/shadows).

## Sources
- Remotion LICENSE.md: https://raw.githubusercontent.com/remotion-dev/remotion/main/LICENSE.md
- Remotion licence FAQ: https://raw.githubusercontent.com/remotion-dev/remotion/main/packages/docs/docs/license/faq.mdx
- Remotion performance/GPU/Docker/Lambda FAQ docs (same repo, packages/docs/docs/{performance,gpu,docker,lambda/faq}.mdx)
- Remotion pricing summaries: https://www.wireflow.ai/blog/remotion-pricing , https://snapcn.dev/remotion-license-pricing , https://adant.ai/guides/remotion-pricing
- npm registry metadata: https://registry.npmjs.org/remotion , /@revideo/core , /@motion-canvas/core , /lottie-web , /@lottiefiles/dotlottie-web
- Revideo README (midrender): https://raw.githubusercontent.com/redotvideo/revideo/main/README.md ; activity info: https://awesome.ecosyste.ms/projects/github.com%2Fredotvideo%2Frevideo
- Lottie text: https://github.com/airbnb/lottie-web/wiki/Text , https://docs.lottiefiles.com/en/integrations/after-effects/09_lottie-compatibility , https://lottie-animation-community.github.io/docs/specs/chars
- nexrender/Adobe licensing threads: https://github.com/inlife/nexrender , https://community.adobe.com/t5/after-effects-discussions/licensing-requirement-to-run-aerender-as-background-job/m-p/14339769
- Local test files: /tmp/claude-0/-home-user-youtube-autopilot/6435c6aa-3455-562e-bfaf-34db6b18c7c6/scratchpad/p1/ (bn.html, bn.png, anim.html, bench.js, par.js)
