# Independent assessment: process, engine, product, workflow

> Status on 28 Nov 2026. This audit ran on the old 17 Nov code on `main`. The live branch, `feat/engine-refine` at `330c04b`, already fixes several of its findings: multi-shot clips, maps, AI pictures, word-timed captions, Modal cloud runs, `--from-package` re-renders and the workflow cache key (now `autopilot-cache-v2-${{ github.run_id }}`). These are still open:
> - A 429 from a used-up daily quota is retried like a short rate limit (`src/autopilot/llm.py:38`).
> - An empty cache file left from before is still read back as a source (`src/autopilot/research.py:113`).
> - Nothing checks that the numbers in the narration appear in a source.
> - There are no thumbnails or chapters.
> - Loudness is one pass at 24 kHz (`src/autopilot/pipeline.py:350`).
>
> The current plan is `docs/2026-11-28-v2-stage-plan.md`. Read the rest of this file as background.

Date: 2026-11-26. Method: the orchestrator read the whole repository and ran the tests (87 pass, 1 skip). It then wrote a first-pass critique and split it into 16 research questions for cheaper agents (Sonnet and Haiku), run in parallel. An Opus advisor challenged the critique in three rounds.

Most vendor and policy sites were blocked by this session's network proxy. Facts are therefore marked:
- **(verified)**: checked against an official page, or measured in a test here.
- **(reported)**: seen only in search results or on third-party pages.

Each of these research notes was written for this assessment. They are kept in `docs/research/2026-11-26/`, along with the route-map prototype and the Bengali rendering comparison image:

| Topic | File |
| --- | --- |
| Policy | r1-policy |
| Language models | r2-llm |
| Sources and fact-check | r3-sources |
| Visuals | r4-visuals |
| Audio | r5-audio |
| GitHub limits | r6-infra |
| Content strategy | r7-content |
| Code verification | r8-code |
| YouTube sign-in | r9-oauth |
| Cloudflare | c1-cloudflare |
| Compute pricing | c2-compute |
| Product constraints | c3-saas-constraints |
| Bangla | n1-bengali |
| Market | n2-market |
| Renderer choice | p1-engine |
| Delivery into publisher apps | p2-delivery |
| Advisor, rounds 1-3 | advisor-round1-3 |

The key findings from all of them are in this document.

## 1. Verdict

The engineering is careful: small modules, tests written first, honest docs with verified/reported tags, safe handling of secrets.

The **product it makes is the weak point.** It turns out one Wikipedia-sourced script, read by an AI voice, over one looped stock clip per section, in the same template every time. That is exactly the pattern YouTube's inauthentic-content rule targets. Its originality case also rests on charts that were cut from scope.

Next steps:
- Spend effort on what viewers see and hear (visual system, audio, packaging) and on the script's inputs, not on infrastructure.
- Prove one pilot video before building any more platform.
- The move to cloud, and the news-reel and brand lines, change *where* the engine runs and *what templates* it needs. They do not change that order.

## 2. What is good and should be kept

- Quote-backed claims, with a hard gate that rejects invented quotes. This is a real differentiator, especially for news.
- Swappable interfaces: `LLM`, `Voice` and the clip finder.
- `# shortcut:` markers and the verified/reported discipline in the docs.
- Kokoro as the English voice. No better free CPU option exists, and F5-TTS is non-commercial (r5).
- Joining sections with the concat demuxer. It is fine: the drift is about 50-75 ms over 8-9 joins, and there are no timestamp gaps (r5, r8 measured). My first draft was wrong to flag it.

## 3. Findings, ranked

| # | Finding | Evidence | Fix |
| --- | --- | --- | --- |
| 1 | **One clip per section, looped.** A 55 s section shows a 10 s clip 5.5 times. Clips as short as 5 s are accepted (up to 11 loops). The first search hit is taken, with no dedupe. | r8 measured (`render.py:61`, `footage.py:23`). First real video: 8 sections used 4 clips. | Several shots per section from different in-points, 15-20 candidates per search, tag filter, no clip used twice. |
| 2 | **No original visuals.** No maps, number cards or charts, although the design's originality argument depends on them. | design doc §9 vs README "Not in this plan" | Route maps: `searoute` + Pillow + Natural Earth render 6 s of 1080p in 4.6 s (r4 prototype, measured). Add number cards and Commons stills with slow pan and zoom. Keep at least 60% of screen time non-stock. |
| 3 | **Script inputs cap quality.** The model sees the first 6,000 chars of 3 Wikipedia hits, mostly intros. Full articles are already cached, so this is a prompt-time cut only. | `script.py:7`, r3 | Split full articles into chunks and pick the most relevant (BM25) up to 16-20k chars, using several queries. Add a base library (UNCTAD chapters CC BY 3.0 IGO, Wikidata, IMF PortWatch). Use trafilatura for owner-supplied URLs. |
| 4 | **The narration is never fact-checked.** Only the `claims` list is. The model can quote one true sentence and narrate an unsupported number. The playbook's South Asia angle cannot come from these sources, so invented local detail is likely. | `checks.py:39` | Check that every number, year and unit in the narration, title, thumbnail text, description and Shorts appears in a source. Pair this with guarded fuzzy quote repair (§6). Then generate claims first, with narration tagged to claim IDs. |
| 5 | **Weakest model, single shot.** `gemini-flash-lite-latest` (a moving alias) writes everything in one JSON call, with no outline or critique. | `__main__.py:41` | Claude writes a beat-level plan for your own channels (subscription allowed for personal use). Paid API for client work. Gemini Flash, Flash-Lite and Gemma are the pinned fallbacks. A different model family checks the writer. |
| 6 | **Audio is far too quiet.** Raw narration measured -32 LUFS against YouTube's about -14. It is 24 kHz mono, with no pauses between sections and no pronunciation fixes. | r5 measured | One narration WAV with pauses. Two-pass loudnorm to -14 LUFS / -1.5 dBTP. 48 kHz. A lexicon for terms like Chattogram and TEU. Optional ducked music from the YouTube Audio Library. |
| 7 | **Captions drift.** Cue times are split by character share: mean worst-case drift 0.68 s, max 1.26 s. Kokoro already returns per-word `start_ts`/`end_ts`, and `voice.py` throws them away. | r8 simulated, r5 read kokoro 0.9.4 | Drive captions and beat cuts from the word timestamps. Upload an `.srt` for long-form instead of burning captions in. Word-highlight captions on vertical formats only. |
| 8 | **No packaging.** No thumbnails, chapters or `.srt`. Shorts are sections cut from the long video: no hook, and a centre crop that throws away about 68% of the frame. | README | 3 Pillow thumbnail variants (Test & Compare takes 3). Chapters from section timings. Shorts written to stand alone, 25-45 s, hook in 2 s. |
| 9 | **No resumability.** The script is saved only at the end. A crash after scripting loses it, and a re-run costs 2-3 more LLM calls. There is no way to re-render an edited script. | r8 reproduced (`pipeline.py:52,87`) | Save the plan first, add `--script` re-render with no LLM calls, skip finished stages. |
| 10 | **Quota waste.** A daily-quota 429 is retried for 85 s, and `calls` counts each retry (4 for one request). | r8 (`llm.py:30`) | Read the 429 body and fail fast on daily quota. Count logical calls. |
| 11 | **Edge cases.** The AI can pick `[0,0]` for Shorts, giving one Short. If no section is 59 s or less, there are 0 Shorts and the run still exits 0. An empty cached source is returned forever. | r8 | Unique indexes. Raise "0 Shorts" as an issue. Heal empty cache files. |
| 12 | **CI cache freezes empty.** With a fixed key and `if: always()`, a first run that fails early saves an empty cache that never updates. | r8 | Use a per-run key with restore-keys, and save only on success. |
| 13 | **GitHub Actions cannot be the product's backend.** GitHub's terms forbid Actions "as part of a serverless application", and for work unrelated to the repository's own software. A 250 MB artifact per run also fills a free private repo's 500 MB storage. | c2 (terms, verified), r6 | Move rendering to real compute (§5). Keep Actions for tests and deploys. |
| 14 | **The plan over-builds.** The Phase 3 Cloudflare dashboard, Phase 4 trend watch, Phase 5 comment bots and Phase 7 approval-off are all planned before one video has been published. | design doc §8 | Freeze them until the pilot passes. For your own channels, review happens in YouTube Studio once the private-upload test passes (§4). |

## 4. Facts in the design doc that changed

- **The YPP bar doubles for new channels on 2027-02-01:** 1,000 subscribers plus 8,000 public watch hours in 365 days, or 20M Shorts views in 90 days. Source: YouTube blog plus TNW, SEJ and vidIQ, August 2026 (verified via search). The channel has not launched, so plan for the new bar: about 120k long-form views a year at 10-minute videos. In practice that is crossed by one or two breakout videos plus a tail, not by averages.
- **Uploads from unaudited API projects may no longer be locked private.** The YouTube Data API revision history has an entry dated 2026-11-02 lifting the lock (my search, reported). One agent still saw the old wording, so test it first:
  1. Set the OAuth app to "In production".
  2. Upload one private video.
  3. Read back `privacyStatus`.
  4. Refresh the token on day 8.
- **GitHub Models is retired** (2026-07-30, github.blog, verified via search).
- **Gemini free tier:** Pro was removed 2026-04-01. Flash is about 20 requests a day, Flash-Lite about 500, Gemma about 14,400 (reported). Pin model IDs.
- **Policy date:** "inauthentic content" was renamed on 2025-07-15, with a clarification in July 2026 (generic or repetitive, off-putting, AI personas giving expert advice).
- **Shorts can be up to 3 minutes** since 2024-10-15. Short ones still work better.
- **US tax on YouTube earnings:** the agents disagree. One says 30% withholding; the advisor thinks a US–Bangladesh treaty gives about 10% royalties. Check the IRS treaty table before quoting income.

## 5. The core engine: what it should become

The product is the pipeline. Long-form explainers, Shorts/Reels, brand promos and news reels are **output profiles**: configuration on one engine, not forks.

```
source adapter -> concept -> claims + beats -> fact gate -> voice -> visual planner -> render compiler -> QA gates -> package
 topic research   angle, hook,   VideoPlan       numbers, names,   language    picks assets after    VideoPlan +       loudness, frames,   per-platform
 article URL/feed title, thumb    (editorial)     dates, repair     pack        beat lengths known   profile + brand   text overflow,      outputs, rights
 product brief    decided first                                                                      kit -> Timeline   eval rubric         ledger
```

- **Two intermediate formats.**
  - `VideoPlan` is the editorial content: verified claims with quotes, and 4-8 s beats with narration tagged to claim IDs and a *visual intent* (`map_route`, `number`, `still`, `stock`, `quote_card`).
  - `Timeline` is the render detail: tracks, timecodes, text and shaping settings, audio buses.
  - Profiles and brand kits are applied **only** when a VideoPlan is compiled into a Timeline. That is what keeps verticals from forking the code.
- **Concept comes first.** Angle, hook, title and thumbnail are decided before the script, and the script must deliver them. Today the title is a by-product of the script call.
- **Every stage is cached by a hash of its inputs.** That gives resume, edit-then-re-render with no repeated LLM calls, and review points (a review state per stage).
- **Profiles set policy as well as format.**
  - Format: aspect ratio, length, hook rule, caption style, pacing.
  - Policy: fact-check strictness, which review gates apply, what outputs to make.
- **Language packs own text normalisation, sentence splitting, numbers, voice and fonts.**
  - English: Kokoro, with word timestamps.
  - Bangla: Azure `bn-BD-NabanitaNeural` or `PradeepNeural` (about $16 per 1M characters, about $0.014 per 60 s reel), Noto Sans and Serif Bengali or Hind Siliguri (all OFL). Bangla is optional but feasible.
  - Kokoro has no Bengali. MMS-TTS and XTTS are non-commercial, so neither can be used.
- **Bugs the Bangla pack must fix (verified here):**
  - `checks._normalise` strips Bengali vowel signs: "প্রথম আলো বাংলাদেশের" becomes "পরথম আল বলদশর". A misspelled quote therefore passes the fact gate.
  - `captions_srt` does not split on "।".
  - `render.py` uses `subtitles=` and `drawtext`. Both misorder vowel signs and break conjuncts (n1 rendered and inspected this). Only `ass=...:shaping=complex` and Pillow with `Layout.RAQM` render Bengali correctly.
- **Evaluation harness.** A small golden set per profile, scored against a rubric by a judge from a different model family, with owner spot checks. Without it, "quality" in an automated product cannot be measured, and prompt or template changes are guesses.
- **Rights ledger.** Every asset's source, licence and attribution, written into the package.
- **Renderer:** see §5a.
- **Discipline.** Four profiles mean four quality bars. Build them one at a time, and generalise only what two real profiles need.

### 5a. Renderer choice

**Ruling: a hybrid behind the `Timeline`. FFmpeg stays the compositor; animated text and brand graphics come from an HTML renderer; Remotion only if a motion designer needs it.**

- **v1, for the pilot: keep FFmpeg as the compositor.** It handles stock, stills with slow pan and zoom, maps as Pillow frames, the audio mix and the encode. It is fast: x264 encodes 60 s in 17.6 s. It is already built.
  - Static cards are drawn with Pillow RAQM.
  - Captions use `ass` with `shaping=complex`.
- **When animated cards, lower thirds and brand templates are needed (item 9 onward):** add an **HTML/CSS + GSAP overlay renderer** in headless Chromium. Render only the graphic segments, as overlays that FFmpeg composites.
  - Bengali shaping: correct, including a per-word highlight span (rendered and inspected here).
  - Determinism: re-seeking the timeline gave byte-identical frames, so golden-frame regression tests are possible.
  - Speed: a 60 s 1080x1920 scene took 74 s to capture on 4 pages and 129 s on 1 page. Rendering only the graphic segments keeps this off the critical path.
  - Designer fit: motion designers can work in web technology, unlike FFmpeg filter graphs.
  - Avoid as the main engine: designer-made Lottie (Bengali text at runtime is unconfirmed), After Effects + nexrender (unclear licensing, no Linux), and Motion Canvas (no release since 2024-12).
- **Remotion** is the off-the-shelf option if a motion designer joins and prefers it.
  - Licence: free for up to 3 people; above that, $0.01 per render with a $100/month minimum (LICENSE.md, verified).
  - Rendering your own templates for clients is allowed.
  - It is a JS/React stack, so spike it on one template against the GSAP harness before adopting it. Revideo (MIT) has a bus-factor risk.
- **Per-reel compute estimate:** about 1.5-3 min wall time on 4 vCPU, about $0.01-0.02. Breaking-news latency under 3-5 min needs TTS and asset fetches to run in parallel, and templates must avoid heavy blur and shadows.

## 6. Rulings on the conflicts the research raised

- **Fuzzy quote repair: yes, with guards, and only in the same change as the narration fact check.** The guards:
  - Score of 85 or more, within a 0.7-1.4 length ratio.
  - Digits, negations, superlatives and capitalised words must match exactly.
  - At most 3 repairs per script; each one is logged.

  A repaired quote is verbatim by construction. Without the narration check, though, the gate would only look stronger.
- **Claude.**
  - For your own channels, the subscription is fine. Use it in Claude Code sessions, or headless with your own token in your private setup.
  - Any work for a client (publisher, brand) must use the API: about $0.14 per long video on Sonnet 5.5, under $0.01 on Haiku 5.5. Enforce this in code.
  - Gemini Flash, Flash-Lite and Gemma are pinned fallbacks.
- **Upload automation for your own channels.** Upload as **private** for review in the YouTube Studio phone app only after a one-upload test passes (see §4). Publishing stays manual. This replaces the planned dashboard.
- **Cadence for your own channel.** No fixed cadence until the pilot passes. Then weekly while the quality gate holds, and every two weeks when it doesn't. Aim for 10-12 minute long-form where retention holds.
- **Captions.** No burned-in captions on long-form; upload an `.srt`. Styled word-highlight captions on vertical formats only.

## 7. Cloud architecture (the PC can stay off)

**Recommendation: Modal for the engine, Cloudflare R2 for storage, with orchestration kept in Python. Add a thin Cloudflare layer (Workers, D1, Access) only when an outside reviewer or client needs a UI.**

| | Modal + R2 (chosen) | All-Cloudflare (Workers + Workflows + Containers + R2 + D1) |
| --- | --- | --- |
| Engine language | Python, as today | Python in a container, plus a TypeScript control plane |
| Compute price | about $0.0236 per vCPU-hour + $0.008 per GiB-hour; $30/month credit on Starter (verified on modal.com) | $0.00002 per *active* vCPU-second (about $0.072/h) + memory; standard-4 max is 4 vCPU / 12 GiB / 20 GB (verified, Cloudflare pricing page) |
| Per long video (4 vCPU, 4-10 min) | about $0.01-0.03 | about $0.03-0.07 |
| Limits | 24 h timeout, parallel beat rendering with `.map`, GPUs available | 4 vCPU cap; containers can be restarted on rollout, so jobs must checkpoint; $5/month minimum |
| Bulk generation | `fn.map(jobs)` | Queues + Workflows |
| Ops | lowest | more moving parts |

- **Storage and delivery: R2.** $0.015 per GB-month and zero egress. Previews are presigned links that stream on a phone.
- **Not GitHub Actions.** Its terms forbid it as a serverless backend (c2). Keep Actions for tests and deploys only.
- **Your Cloudflare question.** Cloudflare *can* run the whole pipeline: Containers went GA in 2026 (reported) and fit PyTorch and FFmpeg. It is excellent for the web layer, storage and CDN. It costs about 2-3 times more per render and needs a second language, so it isn't the best home for the engine itself.
- **No cloud IDE from Cloudflare.** Develop the way you are now: in Claude Code on the web, with the repo on GitHub, `modal run` for real renders, and secrets entered through the environment's credential form.
- **Keep the worker a plain container image**, so it can move to Cloudflare Containers, Cloud Run or a Hetzner box later.
- **Running costs**:

  | Item | Cost |
  | --- | --- |
  | Compute, at your own-channel volume | about $0 (inside Modal's credit) |
  | LLM | $0 on your subscription; client work about $0.01-0.14 per video on the API |
  | TTS | $0 for English; about $0.014 per Bangla reel |
  | R2 storage | a few cents a month |

  The cost to watch at scale is video *delivery*. At 10M views/month, managed streaming (Cloudflare Stream about $7.5k, Mux about $5.9k, Bunny about $2.5k) costs more than Bangladeshi video CPMs earn (about $1-1.65). Self-packaged HLS on R2 is under about $100 (p2, reported; check the R2 terms for video).

## 8. Roadmap: core first

| # | Item | Who | Effort |
| --- | --- | --- | --- |
| 1 | Answer the owner questions (§10). Watch the existing video in full and note the 3 worst things | Owner | S |
| 2 | **Engine core:** `VideoPlan` and `Timeline`, hash-cached stages, resume, `--plan` re-render, review states. Bug fixes from §3 #9-12 | Build | M |
| 3 | **Cloud:** Modal worker image, R2 bucket, secrets, a trigger endpoint and cron. Actions for CI and deploy only | Build + owner (card) | S-M |
| 4 | **Language layer:** packs for en/bn, the Bengali-safe normaliser and sentence splitter, `ass` with `shaping=complex`, Pillow RAQM | Build | S-M |
| 5 | **Source inputs:** BM25-chunked full articles, base library, trafilatura, an article-URL adapter, revision IDs and credits | Build | S-M |
| 6 | **Concept, claims and beats writer:** Claude primary, pinned fallbacks, `script.md` for phone review | Build | M |
| 7 | **Fact gate v2:** narration, title, thumbnail, description and Shorts checks, plus guarded quote repair | Build | S-M |
| 8 | **Audio master:** single narration track, -14 LUFS, 48 kHz, word timestamps, lexicon, optional ducked music | Build | S-M |
| 9 | **Visual planner and render compiler:** multi-shot stock (no loops, dedupe), route maps, number cards, Commons stills with slow pan and zoom, at least 60% non-stock, thumbnails and chapters | Build | M-L |
| 10 | **QA gates and evaluation harness:** loudness, black frames, text overflow and safe areas, rubric judge | Build | S-M |
| 11 | **Pilot, the quality proof:** a 16:9 explainer plus a 9:16 vertical cut written for Shorts/Reels on your own channel. Topic and title picked from an outlier shortlist first. Publish, then read CTR and retention. Run the one-upload private test (§4) alongside | Owner + build | M |
| 12 | **A third profile** (news reel or brand promo), only after the pilot passes and a named outside user exists | Build | M |

Items 2-10 are pilot scope: build each only as far as one good video needs. The advisor estimates about 2-3 weeks of agent work and a few owner hours. The Phase 3-7 plans in the design doc are frozen until item 11 passes: Cloudflare dashboard, trend watch, comment bots, auto-publish, approval-off.

## 9. Scope notes for the verticals (when their turn comes)

- **News reels (publisher apps, e.g. Prothom Alo).**
  - The opportunity is real but contested. Prothom Alo has about 20M+ Facebook followers, about 5.9M YouTube subscribers and an in-house video team. Its editor has spoken of becoming "AI-driven".
  - Similar products were rejected, paused or criticised over errors (McClatchy, USA Today's DeeperDive, Google's article-to-video tool). The quote-grounded fact gate is the real differentiator.
  - Requirements: mandatory editor approval, a kill switch, a corrections flow and visible AI labels in Bangla and English.
  - Pilot integration: a JSON/HLS feed plus a small `<reels-feed>` web component that runs on the site and in an app WebView. No native SDK yet.
  - Delivery economics decide viability (§7). (p2, n2; reported.)
- **Brand and F-commerce promos.**
  - Agencies charge BDT 2.5k-8k per reel; packages run BDT 15-40k/month for about 10 reels.
  - Global tools are cheap, but Bengali support is unconfirmed. Local AI-ad shops exist as services.
  - A narrow monthly reel package paid via bKash is the fastest path to first revenue if wanted (n2; reported, and its sizing is the agent's own estimate).

## 10. Owner questions (answer before item 2)

1. **Cloud billing.** Can you add a card (or virtual USD card) for Modal and R2, and accept about $0-10/month at current volume?
2. **Claude.** Which plan do you have? May a subscription token live in the cloud worker for own-channel jobs only, or should scripts be written only inside Claude Code sessions?
3. **Quality.** Will you review each pilot video against a rubric (about 30-45 minutes each)? Do you confirm the order: English 16:9 explainer plus vertical cut first, and the third profile only when a real outside user exists?

## 11. Facts to verify before relying on them

| Fact | How to settle it |
| --- | --- |
| The 2026-11-02 lift of the private-upload lock | One-upload test |
| Refresh-token life of an unverified app "In production" | Refresh on day 8 |
| US–Bangladesh tax treaty rate | IRS treaty table |
| Current Gemini free quotas | Check in AI Studio |
| Modal's card requirement and Starter credit | Sign-up page |
| R2/CDN terms for serving video | Cloudflare terms |
| Word-boundary timestamps for Azure bn-BD voices | One API call |
| Bangladeshi-accent quality of Bangla TTS | Blind listen by a native reviewer |
| Kokoro speed on the cloud worker | 5-minute smoke test |
