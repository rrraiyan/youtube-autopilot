# Advisor, round 3: the core engine with output profiles

Date 2026-11-26. This supersedes the SaaS, news-lead and brand-lead framings in round 2 and the earlier drafts of round 3. The owner has fixed the scope: **the product is the core quality pipeline. Long explainer, Shorts/Reels, brand and news are output profiles on top of it. No change of business focus.**

Inputs: r1 to r9, c1 to c3, n1, n2, p2 (p1-engine.md had not arrived, so the renderer choice below is provisional), and my reading of the repo.

---

## 0. Bottom line

1. The owner's framing is right, **if profiles are configuration on two shared intermediate representations, not forks**. The coordinator's stage list is close but misses four things: a **concept/packaging stage before the script**, a **split between the editorial plan and the render timeline**, **review gates and content-hash caching** as part of the engine itself, and an **evaluation harness**. Without the last one, "quality" cannot be measured in an automated product.
2. "Quality at YouTube, Insta, brand and newspaper level" is four quality bars, not one. Each needs its own rubric, golden test set and reviewer. **Build profiles one after another and abstract only what two real profiles need (the rule of two).** Profile 1 is the long explainer; profile 2 is a vertical short written for Shorts and Reels. Both are proven on the owner's channel first.
3. **Cloud: Modal for the Python engine, R2 for storage, and no separate control plane yet.** Add a thin Cloudflare Workers/D1/Access layer only when an outside reviewer (an editor or brand client) needs a user interface. The owner develops in **Claude Code on the web** (cloud sessions on the repo) plus `modal run`; no local PC is needed.
4. The repo is **not language-safe today**, and that is cheap to fix now and expensive later:
   - `checks._normalise` uses `[^\w\s]`, which strips Bengali vowel signs and virama. I tested it: "প্রথম আলো বাংলাদেশের" becomes "পরথম আল বলদশর".
   - The caption splitter ignores the danda (।).
   - `render.py` uses `subtitles=` (default shaping) and `drawtext`, both of which N1 verified **break Bengali**.

---

## 1. What the engine must become (a refinement of the coordinator's proposal)

```
source adapter ─▶ CONCEPT ─▶ CLAIMS ─▶ PLAN (beats) ─▶ fact gate ─▶ [review: script]
 (topic | article | brief)  angle, hook,  verified      narration +      per-profile
                            title, thumb  quotes        visual intents   strictness
        ─▶ voice + timing (language pack) ─▶ visual resolver ─▶ COMPILE TIMELINE ─▶ render ─▶ QA gates ─▶ package ─▶ [review: final]
           per-sentence audio, word times    assets per timed   plan × profile ×     backend    media + editorial  per-profile
                                             beat + rights      brand kit                       gates              outputs
```

**Refinements to the proposal**
1. **Concept first.** Angle, hook, title and thumbnail concept (or headline and cover for news, offer and CTA for brand) are decided before the script, and the script must pay them off. Today the title is a by-product of the script call. For YouTube this is the largest single quality lever.
2. **Two intermediate representations, not one.**
   - `VideoPlan` is editorial: concept, claims with quotes, and beats of about 4 to 8 s, each carrying narration, claim IDs and *visual intent* (`map_route{from,to,avoid}`, `number{value,unit,claim}`, `stock{query}`, `photo{asset}`, `quote_card`...). It contains no pixels.
   - `Timeline` is for rendering: tracks, clips with timecodes, text layers with font, style and shaping, transitions, audio buses.
   - The compiler from plan to timeline applies the **format profile and brand kit**. This is what prevents forks: writers never know about aspect ratio, and renderers never know about editorial rules.
3. **Visual planning splits in two.** *Intent* is chosen at writing time, because the writer knows what to show and maps and data need claim values. *Resolution* happens after the voice, once beat durations are known: stock search and selection, map rendering, image crops.
4. **Profiles are policy plus format, and there are only a few.** A profile sets: aspect ratio and safe zones; duration and beat-rhythm targets; hook rules; caption style; fact-gate strictness (explainer: claims sourced; news: every sentence traced to the article, with names and numbers verbatim; brand: claims checked against the brief); required review gates; packaging outputs. Build 2 now.
5. **Language packs own every text-sensitive operation:** normalisation (Unicode NFC, strip only P and S categories), sentence splitting, numerals (Bengali digits, lakh and crore), glossary and lexicon, TTS backend and timing method, fonts, and shaping flags.
   - **en:** Kokoro with its own timestamps.
   - **bn:** Azure bn-BD Neural with per-sentence synthesis; captions through `ass:shaping=complex`; cards through Pillow with RAQM; Noto Sans Bengali or Hind Siliguri.
   - One shaping-safe text path, and `drawtext` banned. Build the bn pack as an interface stub with a shaping regression test now; the voice comes later.
6. **Every stage caches by content hash** in the artifact store, so resuming, editing the script and re-rendering only what changed, and review gates all come free. Today a crash loses the script and a re-run costs 2 to 3 LLM calls (R8).
7. **An asset and rights ledger** records source, licence, attribution and restrictions for every clip, photo, track and font. It feeds the credits automatically and blocks disallowed licences (non-commercial, CC BY-SA where it would be a problem). Every profile needs it.
8. **QA gates come in two kinds.**
   - *Media gates:* loudness at -14 LUFS, duration, black or frozen frames, A/V sync, text overflow and safe zones, a shaping regression image, ffprobe checks.
   - *Editorial gates:* rubric scoring by an LLM judge from a different model family, plus fact-gate results.
   - Run them early: fact gate before voice, plan rubric before render.
9. **The evaluation harness is the quality system.** Each profile gets a golden set (10 topics or articles) re-rendered on every prompt or model change, scored on the rubric, with spot checks by the owner. "Production quality" then means "passes the golden set", not "looked fine once".
10. **Renderer:** v1 is FFmpeg plus libass plus Pillow (already in the repo, cheap, Bengali-correct with the flags above). Remotion/Chromium is a possible second backend, behind the Timeline representation, only when a motion-designed brand or news template needs it (p1 pending; Remotion is free for companies of 3 people or fewer).

---

## 2. Cloud architecture and how the owner develops

**Choice: Modal for the engine, plus R2, with orchestration in Python inside the engine. Add a Cloudflare thin control plane later.**

| | Modal + R2 (chosen) | All-Cloudflare (Workflows + Containers) |
| --- | --- | --- |
| Language | All Python; the stage runner is the orchestrator | TypeScript control plane plus a Python container |
| Build and deploy from Claude Code on the web | Images build remotely (`modal deploy`, no Docker needed; verify) | Needs Docker to build images, so deploys go through GitHub Actions |
| Long renders | Up to 24 h timeouts; parallel `.map` fan-out for beats | Capped at 4 vCPU; instances can be recycled (SIGTERM, 15 min grace) |
| GPU later (self-hosted voices, upscaling) | Yes | No |
| Cost at the owner's volume | About $0 ($30/month credit; about $0.01 per render) | $5/month minimum (Workers Paid); about $0.02 to $0.07 per render |
| Where Cloudflare still wins | R2 with zero egress; later Access (free under 50 users), D1, a web UI for outside reviewers | — |

Keep the worker as a plain container image with one entrypoint (`autopilot stage <name> --job r2://…`), so moving to Cloudflare Containers or Cloud Run later is a deployment change, not a rewrite. Move GitHub Actions back to tests and `modal deploy` only; its terms don't cover rendering (C2).

**How the owner develops without a local PC**
1. Claude Code cloud sessions on the GitHub repo, from a browser or phone: agents edit, run the unit tests (fakes) in the session, and call `modal run` for real renders on Modal.
2. Modal and R2 tokens are stored as environment secrets (requested through the credential form, never pasted in chat).
3. Previews: presigned R2 links to faststart MP4s, which stream in a phone browser.
4. Triggering: a Modal web endpoint (a small form), a Modal cron for the weekly run, or a request in a Claude Code session.
5. Writing for the owner's own channel may use the Claude subscription (the owner has OK'd it). Enforce this in code: the subscription provider is allowed **only for the own workspace**. Any client output uses API keys (paid Gemini or Claude). Gemini free tier stays as the fallback for own jobs.

Later, only when an outside reviewer exists: Cloudflare Workers (UI and API), D1 (jobs and reviews), Access (editor login), all calling Modal. For later delivery of vertical video in quantity, self-packaged HLS on R2 is far cheaper than per-minute services: Stream is about $7.5k at 10M minutes vs about $5 to $30 on R2 (p2). Check R2 video terms first.

---

## 3. Ranked roadmap: the core first

| # | Item | Who | Effort | Impact |
| --- | --- | --- | --- | --- |
| 1 | Owner decisions (section 4); watch the existing video (10 min) | Owner | S | Gating |
| 2 | **Engine core:** `VideoPlan` and `Timeline` representations, stage runner with hash caching on the artifact store (local or R2), resume, re-render from any stage, review-gate states, R8 fixes, pinned models | Build | M | Foundation |
| 3 | **Cloud:** Modal worker, R2, presigned previews, web-endpoint trigger, cron, notifications; Actions for CI and deploy only | Build; owner opens accounts | S–M | "Can't run locally" |
| 4 | **Language layer:** pack interface, en pack, Unicode-safe text, one shaping-safe text path, bundled fonts, bn stub plus shaping regression test | Build | S–M | Cheap now, costly later |
| 5 | **Source adapters:** topic research (full Wikipedia articles ranked by BM25, base library, trafilatura); article-URL adapter on the same extractor | Build | S–M | High |
| 6 | **Concept, claims and beats writer** with visual intents; provider policy (subscription for own workspace only); cross-family critique | Build | M | Very high |
| 7 | **Fact gate v2:** profile strictness, narration and number checks, guarded quote repair | Build | S–M | High |
| 8 | **Audio master and timing:** -14 LUFS, 48 kHz, pauses, lexicon, optional music | Build | S–M | High |
| 9 | **Visual resolver and compiler v1:** multi-shot stock with no loops, route maps, number cards, stills; plan × profile × brand kit compiled to a timeline; FFmpeg/libass/Pillow backend | Build | M–L | Very high |
| 10 | **QA gates and evaluation harness:** media gates, rubric judge, golden set per profile | Build | S–M | High: makes quality measurable |
| 11 | **Own-channel pilot:** profile 1 (16:9 explainer) plus profile 2 (9:16 short written for Shorts/Reels); thumbnails, chapters, SRT; hand publish; decision rules | Owner + Build | M | Very high: the quality proof |
| 12 | **Profile 3, chosen by a real external user** (news reel: article adapter, bn voice, strictest gate, editor UI on the thin Cloudflare layer; *or* brand promo: brief adapter, brand kit, music licensing) | Build + Owner | M–L | Gated on #11 passing and a named user |

**Cut or deferred:** a plugin framework, more than two profiles before the pilot, Remotion before a motion-designed template exists, the Cloudflare UI before an outside reviewer exists, CLIP, the concat fix, auto-publish.

---

## 4. Owner questions (must be answered before the build starts)

1. **Accounts and spend:** "Can you add a card (or a virtual USD card) for Modal and Cloudflare R2, and accept about $0 to $10 a month now?" If not, a stopgap: GitHub Actions for the own channel only, at low volume.
2. **Claude:** "Which plan do you have? May a `claude setup-token` token live in the cloud worker for own-channel jobs only? Or should scripts be written only inside Claude Code sessions?"
3. **Quality owner and order:** "Will you review each pilot video against a written rubric (about 30 to 45 minutes per video)? Do you confirm that profiles 1 and 2 (English explainer plus vertical cut, shipping channel) come first, and that profile 3 waits for a named outside user?"
