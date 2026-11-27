# Chat notes: "Process efficiency analysis"

- Cloud session: `session_01WKx4G9wvjnKqDHyhMLdfmn` (started from the owner's phone).
- Dates: 2026-11-26 to 2026-11-27.
- Purpose: these notes let a chat on the owner's PC continue the work.
- Related files on branch `ccr-913e6b48-yta2rp`:
  - `docs/2026-11-26-independent-assessment.md`: the full audit.
  - `docs/2026-11-27-roman-concrete-v2-plan.md`: the plan for the current stage.
  - `docs/research/2026-11-26/`: all agent research notes, the advisor rounds and the prototypes.

## Where things are

- Branches:
  - **`ccr-913e6b48-yta2rp`**: this chat's work. It now also contains the live branch `ccr-235c6b3e-ljf8aw`, merged on 2026-11-27, so the latest code and these docs are together.
  - **`chat-notes/process-efficiency-analysis`**: this file only, on top of the branch above.
  - **Live code**: `ccr-235c6b3e-ljf8aw` (PR #3, the reels speed-up, into `feat/engine-v6emyl`). `feat/engine-v6emyl` holds the main engine work. `main` is stale (17 Nov).
  - **`feat/animate-3d`**: separate 3D story work (Modal story runs, fixer agents, props, a GitHub render workflow). It is not merged into the live branch and not needed for the current stage.
- **Important:** the first audit (26 Nov) was done on the OLD 17 Nov code, because the session started on a branch made from `main`. On 27 Nov the newer branches were found and the plan was redone against `ccr-235c6b3e-ljf8aw`. Section A findings still hold as principles. Some are already fixed in the newer code (multi-shot clips, maps, AI pictures, music, word-timed karaoke captions, Modal cloud, `--from-package` re-render).

## Owner requests and decisions (in order)

- **2026-11-26, the request:** "As an independent assessor analyze the whole process, engine, product, workflow everything … deploy individual cheap agents … use another opus as /advisor."
  - Done: an Opus advisor ran 3 rounds, and 19 Sonnet/Haiku agents did the research.
  - There is no `/orchestrator` or `/advisor` skill; the role was done by hand.
- **2026-11-26, cloud and SaaS:**
  - Request: "I cant keep running it locally. Its gonna be a scalable saas … the whole process must move to cloud and at least have the architecture to support future bulk generation. Whats the best and cheapest option … maybe even work on the same workspace? Does cloudflare offer that?"
  - Answer: Cloudflare can run it all, but the recommendation is Modal for the engine plus R2 for storage. Details in section C.
- **2026-11-26, scope correction:** "for YouTube we wont sell, we'll make YouTube and insta type videos ourselves. And we'll tweak this to support news portals like prothom alo … and also for brand marketing … For our personal video generation, yeah we can use claude."
  - Accepted: own channels may use the Claude subscription. Client work needs an API key.
- **2026-11-26, language:** "It need not necessarily be in bangla, but just check that alright."
  - Done: Bangla is feasible (section D).
- **2026-11-26, news thesis:** "I meant for prothom alos app or other newspapers … this is a first mover advantage here. How do i create that on a production level quality!"
  - Answered: production requirements for a newsroom customer (section E).
- **2026-11-26, main decision (owner overrode my framing):** "Wait wait. That doesnt lead. That's the scope. Lead is the base product. An automated video generation pipeline for quality videos (hooks, explainer, youtube level, insta level, brand or newspaper level as well maybe) but the core is the pipeline … I dont think changing the whole focus is necessary here."
  - Accepted. **The product is the core pipeline. Verticals are output profiles on it.** Do not pivot.
- **2026-11-27, the Roman concrete request:** "check the other chats and my folder … check the project continuation and video generation quality and product direction chat thoroughly … which fixes and updates do we implement right now so we can get a better version of the roman concrete videos? that should be actually good and publishable."
- **2026-11-27, latest instructions:**
  - "i want to run roman concrete with all fixes."
  - "integrate graphs charts etc where relevant that make it interactive, engaging, and human."
  - "i do not have a reference channel in mind right now. i'll provide you that. i'll merge the pull request after github runs their checks … then you can start the build. for now make the plan properly."
  - Asked whether friends can pool Claude tokens. Answer: no (section F).
  - Corrected me: "no product direction was set in video generation quality and product direction chat, read properly with the html file." I could not read that chat (section H).
- **2026-11-27:** "remote control on … im on my pc already. do i need to start another chat on claude code now?"
  - Answer: yes. Start a local Claude Code session on the PC in the YouTube Autopilot folder (section H).

## A. Process audit findings (26 Nov, against the 17 Nov code; recheck each on the live branch)

- **Strengths to keep:**
  - Tests written first, small modules, honest verified/reported docs, `# shortcut:` markers.
  - The hard quote gate.
  - Swappable LLM, voice and clip-finder interfaces.
  - Kokoro for English.
- **Product risk:**
  - The output (AI script + TTS + generic stock + same template) is the pattern YouTube's inauthentic-content rule targets: renamed 2025-07-15, clarified July 2026, judged at channel level.
  - Originality has to come from custom visuals (maps, data/charts), real storytelling and a human in the loop.
- **Problems found then, measured by the R8 agent:**
  - One clip looped per section (a 10 s clip ran 5.5 times in a 55 s section; clips as short as 5 s were accepted).
  - First search hit taken; no dedupe.
  - The model saw only the first 6,000 chars of 3 Wikipedia hits.
  - Narration never fact-checked; only the `claims` list was.
  - Single-shot `gemini-flash-lite-latest` script.
  - Audio at -32 LUFS against YouTube's ~-14.
  - Captions split by character share, drifting up to 1.26 s.
  - No thumbnails, chapters or `.srt`.
  - No resume: a crash after the script step lost it and cost 2-3 LLM calls.
  - A daily-quota 429 was retried for 85 s, and every retry counted as a call.
  - Shorts edge cases: duplicate index, 0 Shorts still exiting 0.
  - A fixed CI cache key, so a first run that fails early freezes an empty cache.
  - GitHub Actions' terms forbid using it as a serverless backend for customer work.
- **Not a problem:**
  - AAC concat drift is ~50-75 ms total. Dropped.
- **Process critique (advisor):**
  - Heavy infrastructure was planned (dashboard, trend watch, comment bots, approval-off) before one video was proven.
  - No quality evaluation: the AI scorecard gives 25/25 to everything.
  - Packaging (title, thumbnail) was a by-product of the script call.
  - Approval should happen at script stage, not after the render.
- **Bangla bugs (verified on the old code; recheck on the live branch):**
  - `checks._normalise` strips Bengali vowel signs ("প্রথম আলো বাংলাদেশের" → "পরথম আল বলদশর"), so misspelled quotes pass.
  - `captions_srt` doesn't split on "।".
  - FFmpeg `drawtext` and default libass `subtitles` misorder Bengali vowel signs and conjuncts.

## B. Facts that changed (research, 26-27 Nov)

- **YPP:** new channels need 1,000 subscribers plus 8,000 watch hours/365 days, or 20M Shorts views/90 days, from 2027-02-01. Confirmed via the YouTube blog and press. About 120k long-form views a year at 10-min videos; realistically 1-2 breakout videos.
- **Uploads:** the YouTube Data API lock that made unaudited-project uploads private was reportedly lifted on 2026-11-02 (revision history). One agent still saw the old text, so test with one private upload and check the refresh token on day 8.
- **Sign-in tokens:** OAuth apps in "Testing" have refresh tokens that expire after 7 days. "In production" probably fixes this; forum reports disagree.
- **GitHub Models:** retired 2026-07-30.
- **Gemini free tier:** Pro removed 2026-04-01; Flash ~20 requests/day, Flash-Lite ~500, Gemma ~14,400 (reported). Pin model IDs.
- **Shorts:** up to 3 min since 2024-10-15.
- **Disclosure:** the AI-content label is likely not required for generic TTS over real footage. The label does not reduce reach.
- **Tax:** unresolved. R1 says 30% withholding; the advisor says a US-Bangladesh treaty gives ~10%. Check the IRS table.
- **Meta:** ended Reels bonus, in-stream ads and Performance Bonus on 2025-08-31 (reported).

## C. Cloud recommendation (accepted direction; owner already uses Modal)

- **Engine on Modal + Cloudflare R2 storage. Keep Python everywhere.**
  - Modal costs ~$0.0236/vCPU-h with a $30/month credit; about $0.01-0.03 per long video.
  - Cloudflare Containers: standard-4 is 4 vCPU/12 GiB/20 GB at $0.00002 per active vCPU-second, about $0.03-0.07 per video. That is roughly 2-3x Modal, needs a TypeScript control plane and has a 4 vCPU cap.
  - Cloudflare is best for the web layer, R2 (zero egress) and the CDN.
  - Cloudflare has no cloud IDE.
- **GitHub Actions:** tests and deploys only.
- **Dev workspace:** Claude Code sessions plus GitHub.
  - Cloud chats cannot drive Modal: gRPC is blocked by the proxy (handover).
  - Modal runs start from the owner's PC.
- **Delivery at scale:** at 10M views/month, managed streaming (Cloudflare Stream ~$7.5k, Mux ~$5.9k, Bunny ~$2.5k) costs more than Bangladeshi CPMs (~$1-1.65) earn. Self-packaged HLS on R2 costs under ~$100. Check R2's terms for video.
- **LLM costs (Claude API, 2026-11 prices):** at ~20k input + 10k output tokens per video:

  | Model | Price per 1M tokens (input / output) | Per video |
  | --- | --- | --- |
  | Sonnet 5.5 | $2 / $10 | ~$0.14 |
  | Haiku 5.5 | $0.10 / $0.50 | <$0.01 |
  | Opus 5.5 | $4 / $20 | ~$0.28 |

  Batch halves these.

## D. Bangla (optional, verified feasible)

- **TTS:** Azure `bn-BD-NabanitaNeural` / `bn-BD-PradeepNeural`, ~$16 per 1M characters, ~$0.014 per 60 s reel.
  - Kokoro has no Bengali.
  - MMS-TTS and XTTS are non-commercial.
  - Word timestamps for the Azure bn-BD voices are untested.
- **Rendering:**
  - Only `ass=...:shaping=complex`, Pillow `Layout.RAQM` and headless Chromium shape Bengali correctly. Each was rendered and inspected; images are in `docs/research/2026-11-26/prototypes/`.
  - Fonts: Noto Sans/Serif Bengali, Hind Siliguri (OFL).
- **Bugs to fix:** a language-pack layer must own the normaliser, sentence splitter, numbers, voice and fonts.

## E. Core engine design (recommended; accepted framing: core pipeline + profiles)

- **Stages:** source adapter (topic / article URL / brief) → concept (angle, hook, title, thumbnail decided first) → claims + beats → fact gate → voice (per-language pack) → visual planner → render compiler → QA gates → package.
- **Two intermediate formats:**
  - `VideoPlan`: editorial content (claims, 4-8 s beats, visual intent).
  - `Timeline`: render detail.
  - Profiles and brand kits apply only when a VideoPlan is compiled into a Timeline. That avoids forking the code per vertical.
- **Engine features:**
  - Stages cached by a hash of their inputs: resume, edit and re-render, review states.
  - An evaluation harness: a golden set per profile, a rubric judge from a different model family, owner spot checks.
  - A rights ledger.
- **Renderer:** FFmpeg compositor now. Later, an HTML/CSS+GSAP overlay renderer in headless Chromium for animated brand graphics:
  - Bengali correct; deterministic frames.
  - A 60 s 1080x1920 scene captured in ~74 s on 4 pages.
  - Remotion is optional: $0.01/render, $100/month minimum above 3 people.
  - Avoid Lottie for text, and avoid After Effects/nexrender.
- **Fact gate v2:** guarded fuzzy quote repair (score ≥85, length ratio 0.7-1.4, digits/negations/superlatives/capitals must match, max 3 repairs), only shipped together with the narration number/date check.
- **Discipline:** build one profile at a time; generalise only what two real profiles need.

## F. Claude subscription and token pooling (owner asked 27 Nov)

- **Own channel: allowed.** Two routes; the owner has not chosen yet.
  - (a) Cleanest: write `script.json` inside a Claude Code session, then let Modal render with `--from-package`.
  - (b) Automatic: `claude setup-token` (one-year token) stored in the Modal secret `autopilot-keys` as `CLAUDE_CODE_OAUTH_TOKEN`, with the CLI in the image and `claude -p` called by the writer slot.
  - Either route uses the plan's normal limits.
- **Client work:** API key only, enforced per profile in code.
- **Friends pooling subscriptions: no.** That is account sharing under Anthropic's consumer terms and risks their accounts. Alternatives:
  - a shared API account they top up;
  - each friend makes videos in their own sessions with their own plan.

## G. Market and scope notes (research only; owner kept them as scope, not lead)

- **News reels:**
  - Prothom Alo: ~20M+ Facebook followers, ~5.9M YouTube subscribers, an in-house video team; the editor talks of becoming "AI-driven".
  - AI news video elsewhere drew backlash: McClatchy rejected, USA Today's DeeperDive paused, Google's article-to-video misrepresented stories.
  - Needs: mandatory editor approval, a kill switch, a corrections flow, visible AI labels.
  - Pilot integration: a JSON/HLS feed plus a `<reels-feed>` web component (site plus app WebView); no native SDK yet.
  - Prothom Alo's video CPM is ~Tk 200 (~$1.65).
- **Brands:**
  - Agencies charge BDT 2.5k-8k per reel, or 15-40k a month for ~10 reels.
  - The N2 agent suggested a narrow F-commerce reel package (8 reels for BDT 8-15k a month via bKash) as the fastest first revenue.
  - Year-1 sizing is the agent's own guesses: news 1-3 customers; brands 15-40 SMEs.
- **Payments:**
  - Stripe is not available to Bangladesh businesses.
  - Lemon Squeezy pays out to Bangladesh.
  - Local gateways need a trade licence.
- **Production quality for a newsroom:**
  - Every sentence traceable to the article.
  - Templates designed by a motion designer.
  - Breaking-news reel in under 5 min.
  - Automated QA, an SLA, an audit log.
  - People: a motion designer and a native Bangla editor in the pilot.

## H. Roman concrete: state, owner verdict, plan

- **v1** (26 Nov, Modal, live code):
  - 8:22 long video plus 5 reels; took 1,175 s; 7 AI calls; Gemini 3.8 voice "Charon".
  - 34 reused pictures (1,023 of 2,080 candidates rejected; free AI allowance ran out).
  - Wrong pictures: a London "Pantheon Theatre" engraving, a TV "Q&A goodnight" screen, a modern bridge.
  - Picture fixes landed 26 Nov but are untested on a real run.
- **Owner verdict (27 Nov, from the "Project continuation" chat):** "the motion was not that good. some shots were shown for way too long, and was irrelevant for some time. and the left to right motion on a still picture, like the dome on episode 1, was very fast and weird and it looked cheap … using more videos, more pictures, and motions … relevant, captivating, and interesting … better than before. the narration should also be more captivating and storytelling."
- **Causes found in the live code:**
  - `render._still` scans a wide photo edge to edge over the whole shot, ~1,000 px/s on 2-3 s reel shots.
  - `motion.camera` truck and orbit moves always cover their full `MAX_DISP`.
  - `pipeline.Footage.shot` lets `self.last` run on and `_again` reuses earlier pictures.
  - The history playbook says "calm, never sensational".
  - The writer is `gemini-3-flash-preview`.
  - Stock has almost nothing ancient.
- **Plan** (`docs/2026-11-27-roman-concrete-v2-plan.md`): stage "Quality v2", one publishable video is the gate; dashboard, scheduler, story/3D, brand and the SaaS layout stay frozen. Workstreams:
  - **A. Motion:** pans ≤ ~3% of frame width per second; travel scaled by length; shots under 3.5 s get a push-in only; no orbit under 4 s; reels crop on the subject.
  - **B. Pictures:**
    - A topic picture bank of 30-60 CLIP-checked pictures from broad queries.
    - Hold cap 6 s for long-form, 3 s for reels.
    - Each picture at most twice, never back to back; more than 5 fallbacks counts as an issue.
    - Internet Archive and Commons video added.
  - **C. Data scenes (owner's request):**
    - `compare_bars` (Roman harbours ~2,000 years vs modern seawalls 50-100), `counter`, `timeline`, `process`, `map_route`/`map_locate`.
    - 4-6 per video plus 1-2 per reel, every number source-checked.
    - Animated over a darkened moving photo, not a blank card.
    - "Pause and guess" beats and on-screen questions.
    - Rendered with Pillow RAQM frames → FFmpeg.
  - **D. Narration:**
    - Claude writer with Gemini fallback.
    - Concept step first (title, hook, central question, 3 reveals, data beats).
    - Playbook rewritten for storytelling: a scene with a person, an open question, a reveal every 45-60 s, stakes today.
    - New voice style tags.
    - Narration number check.
  - **E. Sound:** -14 LUFS, 48 kHz, pauses between sections, music on the Modal volume (missing in cloud runs today), ducking, some cross-fades.
  - **F. Checks:**
    - Automatic checks for holds, repeats, loudness, frozen/black frames, text overflow and data-scene numbers.
    - A Claude contact-sheet review before the owner watches.
  - **G. Recheck old bugs** on the live branch: 429 retry, Shorts edge cases, empty cache file, fixed CI cache key.
- **Runs:**
  - v1b: the existing script with A+B+E via `--from-package`, no AI calls.
  - v2: the full set.
  - The owner scores the 5 niche-test rows plus motion, data scenes and narration. Publishable means ≥4/5 on every row.
- **Timing:** v1b tonight is likely once the build starts. A full v2 tonight only if the go-ahead comes within ~2 h; archive video may slip. Runs start from the owner's PC.

## What was built in this chat

- Docs only; no engine code was changed.
  - `docs/2026-11-26-independent-assessment.md`
  - `docs/research/2026-11-26/*` (19 notes, the 3 advisor rounds, the route-map prototype, the Bengali render images)
  - `docs/2026-11-27-roman-concrete-v2-plan.md`
  - This file.
- Merged `origin/ccr-235c6b3e-ljf8aw` into `ccr-913e6b48-yta2rp` (2026-11-27).

## Access problems (as of 27 Nov)

- **Folder:**
  - Remote Control lists "YouTube Autopilot" (also "GRE Practice Centre" and "Desk Pet") on computer "Raiyan", but the PC does not offer them to cloud sessions.
  - Likely fix: update the Claude desktop app on Windows.
- **The "Automated video content platform action plan" chat (`session_01WKx4G69j3XKYy9XGSRNqhx`):**
  - Refused: it only accepts trusted-device requests, and this session was started from the phone.
  - The owner says it is crucial and that it holds the "video generation quality and product direction" discussion and an HTML file.
  - **It has not been read. Its decisions are unknown and may change the plan.**
- **Agreed fix:** start a local Claude Code session on the PC in the project folder. It can read the folder and that chat, and run Modal. Suggested first message:
  1. Check out `ccr-913e6b48-yta2rp` (or this branch).
  2. Read the action-plan chat and its HTML; summarise its product-direction decisions and say where they differ from the v2 plan.
  3. Make a frame contact sheet of `out/cloud/why-roman-concrete-outlasts-modern-concrete`.
  4. Build nothing until the owner's go-ahead.

## Open questions and next actions

- **Owner:**
  - Merge PR #3 after its checks pass.
  - Give a reference look (2-3 videos, or a direction). The default if none is given: documentary storytelling, slow cinematic motion, a data scene every ~90 s, a warm narrator.
  - Choose the Claude route: session-written scripts or the token in Modal.
  - Give the go-ahead for the build.
  - Rotate the Modal token, which was pasted in a chat once (handover).
  - Delete the private handover page accidentally published by the "Project continuation" chat: `https://claude.ai/artifact/D83vyKX1GqJLCnuQGVASqg`.
  - Decide when `feat/engine-v6emyl` goes into `main`.
  - Decide whether `feat/animate-3d` joins the live line.
  - Add a card to Modal for GPU later (handover).
- **Product:**
  - The product-direction decisions in the action-plan chat are unknown (see above).
  - Reconcile with the "Team collaboration" chat. It proposed GitHub Projects, a folder per product, CODEOWNERS, a decisions folder and CLAUDE.md files, and is still waiting on the owner's "go ahead".
- **To verify:**
  - The lifted private-upload lock and the day-8 refresh-token test.
  - The US-Bangladesh tax treaty rate.
  - Current Gemini free quotas.
  - R2/CDN terms for serving video.
  - Azure bn-BD word timestamps.
  - Bangla TTS accent quality (blind listen).
  - Cloudflare's daily-allowance reset behaviour.
  - Whether the FLUX models moved to the paid plan.
