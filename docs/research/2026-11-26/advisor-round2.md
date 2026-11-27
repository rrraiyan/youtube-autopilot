# Advisor, round 2 (revised for the owner's SaaS scope change)

Date 2026-11-26. Inputs: r1 to r9, c1 to c3, the coordinator's notes, and my round 1 (`advisor-round1.md`). Most outside facts are search-snippet level. Where a decision rests on an unconfirmed fact, I say so.

---

## 0. Bottom line

1. **The SaaS premise is premature, and as "bulk generation of AI faceless videos" it is unsound.** That framing is exactly the pattern YouTube's inauthentic-content rules target. It is a crowded, commoditised market. It contradicts the owner's stated constraints (little time, $0). And no one has yet watched a single output video in full. A **quality-first, sourced, map- and data-led explainer studio with human review** may survive as a niche, but only after it is proven.
2. **Build for multi-tenancy now, but don't build SaaS features yet.** The seams cost a few days: job specs, idempotent stages, object storage, per-workspace config, stateless workers. The SaaS features cost weeks to months: auth, billing, a dashboard, Google verification, an API audit. Build the seams; gate the features on evidence.
3. **Cheapest way to move to the cloud now: Modal for the Python render worker plus Cloudflare R2 for storage.** About $0 a month at the owner's volume: Modal's $30/month credit covers roughly 2,800 renders at C2's model. Add a Cloudflare Workers control plane (API, dashboard, D1, queues) only when there are customers. Cloudflare *can* host everything, since Containers have been generally available since 2026-04, but rendering costs 2 to 6 times more there, instances are capped at 4 vCPU and can be recycled mid-job, it requires Workers Paid, and orchestration is TypeScript-first. It also offers **no development workspace**. Claude Code on the web, which the owner already has, is the workspace.
4. **GitHub Actions must stop being the render backend.** GitHub's terms exclude it for a SaaS (C2 quotes the clause). Even for the owner's own channel it is a stretch. Keep Actions for tests and deployment only.
5. **The product's value is still the quality work** from round 1: research input, the claim-first writer, the fact gate, maps and data visuals, audio, packaging. For a SaaS, that quality *is* the differentiator. The owner's channel becomes **tenant #1**: the proof of quality and the marketing case.

---

## 1. The SaaS premise

### 1.1 Why the premise as stated fails
| Issue | Evidence | Consequence |
| --- | --- | --- |
| Platform policy | The inauthentic-content rules (2025-07-15, clarified 2026-07) target mass-produced, templated, replicable-at-scale content and are applied channel-wide (R1, C3) | Customers using a "bulk" tool get demonetised and churn. API audit reviewers read bulk upload as a spam enabler. **If Google revokes the API project, every tenant loses upload at once.** |
| Market | Crowded with funded tools (InVideo, Pictory, Fliki, HeyGen, Revid, AutoShorts-type products, CapCut), many with generative video built in (my knowledge) | A solo, $0, Bangladesh-based entrant cannot win on volume, price or features |
| Owner time | "Little weekly time" (design doc) | A SaaS needs weekly hours for support, sales, billing, abuse handling, compliance and uptime. **This is the biggest blocker, and it is not technical.** |
| Money rails | Stripe doesn't support Bangladesh. Lemon Squeezy lists BD payouts; Paddle is possible; a US LLC is the other route. Bangladeshi cards often can't pay for foreign cloud services (C3) | Both paying for infrastructure and getting paid need setting up before launch |
| Proof | The Phase 2 gate has not been passed; no full-length watch of any output | Selling output whose quality hasn't been shown even on one channel |
| $0 rule | Workers Paid ($5/month), paid LLM APIs for customer data (Gemini's free tier allows human review and training; Claude subscription tokens are not allowed for products), domain, merchant-of-record fees | $0 ends at the first customer. That is fine if the owner accepts it. |

### 1.2 Positioning that could survive
- **"Sourced explainer studio"**: every claim carries a quote and a source link; route maps and data cards are generated from public datasets (IMF PortWatch, UNCTAD); human review of script and video is required; caps per channel; no auto-publish; no "bulk" marketing. The selling point is "good enough to monetise", not "1,000 videos a month".
- **Hypothesis to test, not a recommendation: B2B logistics explainers.** Freight forwarders, logistics SaaS companies, maritime training and port-community marketing teams need route and regulation explainer videos for LinkedIn, websites and YouTube. They **don't depend on YPP**, so the monetisation-policy risk mostly disappears and willingness to pay is higher. The owner's niche and location (Bangladesh's garment-export and forwarding sector) fit. Test it in the concierge stage.
- "Bulk" survives only as **internal capacity**: batch drafts for review, Shorts variants, language versions. It must never mean unreviewed uploads to a monetised channel.

### 1.3 Recommendation
Stage-gate it (section 3). Prove quality on tenant #1, then serve 3 to 5 design partners by hand ("concierge"), and build self-serve only if at least 3 of them pay or commit. Do the architecture seams now, because they also fix today's real bugs (no resume, no re-render, running locally).

---

## 2. Reference architecture

```
                 ┌──────────── Control plane (Stage 3+: Cloudflare) ─────────────┐
 Browser/phone → │ Workers: API + dashboard (static assets) · auth (Clerk/Better  │
                 │ Auth) · D1 or Postgres: workspaces, jobs, reviews, usage ·      │
                 │ per-workspace quota gate (Durable Object or DB counters) ·      │
                 │ billing webhooks (merchant of record) · Queues for fan-out       │
                 └───────────────┬─────────────────────────────▲─────────────────┘
                     enqueue(job_id)                    status callbacks
                                 ▼                             │
                 ┌──────────── Data plane (Stage 1+: Modal) ─────┴────────────────┐
                 │ orchestrate(job): research → plan/write → fact gate →          │
                 │   [SCRIPT REVIEW] → voice → visuals (fan-out per beat) →        │
                 │   compose → package → [VIDEO REVIEW] → deliver                  │
                 │ Each stage: stateless container, input = artifact keys,         │
                 │ output = artifact keys, idempotent by input hash                │
                 └───────────────┬────────────────────────────────────────────────┘
                                 ▼
                 R2 (no egress fees): tenants/{ws}/jobs/{job}/{stage}/… ·
                 shared caches (stock clips, Natural Earth, fonts) · lifecycle deletion
```

**Design rules**
1. **The job spec and artifacts are the contract.** `job.json` (workspace, topic, sources, options, model choices) goes in. Each stage writes `sources/`, `plan.json` (beats), `audio.wav` plus `timings.json`, `shots/`, `video.mp4`, `shorts/`, `package/` and `status.json`. Resume, re-render from any stage and "edit the script, re-render only downstream" all fall out of this. The worker is a plain container image with one CLI entrypoint (`autopilot stage <name> --job r2://…`), so it moves between Modal, Cloud Run Jobs, Fly, Hetzner and Cloudflare Containers without a rewrite.
2. **Tenancy is config.** A workspace holds a playbook (the current `playbook.md` becomes per-workspace data; the code already takes it as a string), a brand kit (fonts, colours, map style), voice, pronunciation lexicon, limits, and an optional YouTube connection (encrypted token). Every storage key and database row carries `workspace_id` from day 1.
3. **Review is a job state, not a side tool.** The states are `awaiting_script_review` and `awaiting_video_review`. This is both the product's policy position and its learning data: decisions and notes are stored.
4. **Orchestration stays in Python, on the worker side, through Stage 2.** It is one language, and the stages are already Python. In Stage 3, Cloudflare Workers enqueue jobs on Modal over HTTP and receive webhooks. Cloudflare Workflows is the alternative only if you consolidate onto Cloudflare Containers later.
5. **Providers sit behind interfaces with per-job cost accounting:** LLM (Gemini paid tier as the default for tenants, Claude API as a quality tier, the free tier only for the owner's own non-customer jobs), TTS (Kokoro self-hosted; Deepgram Aura through Workers AI as an optional paid voice at about $0.09 to $0.18 per video), stock (Pexels or Pixabay with shared caching and per-workspace rate limits), upload (none, private upload, or later audited upload).
6. **Phone review without the YouTube API:** a presigned R2 link to a faststart MP4 streams in a phone browser at zero egress cost, sent by email or Telegram. This removes the 200 MB-download problem that made the API upload attractive.

**Cost, at C1 and C2 figures (REPORTED, verify):**

| Monthly volume | Compute (Modal) | R2 | LLM (paid Flash about $0.03, Sonnet about $0.25 per video) | Fixed | Total |
| --- | --- | --- | --- | --- | --- |
| Own channel, about 10 | $0 (credit) | $0 | $0 (session or free tier) | $0 | **about $0** |
| 100 (design partners) | $0 (credit) | under $1 | $3 to $25 | $5 Workers Paid, domain | **about $10 to $35** |
| 1,000 | about $0 to $10 net | about $4 | $30 to $250 | $5 plus auth free tier | **about $40 to $270** |
| 10,000 | about $75 net | about $40 | $300 to $2,500 | Modal Team ($250) if over 250 concurrent | the LLM choice dominates |

Compute is never the problem. LLM model choice, engineering time and owner time are. GPU doesn't pay off (C2). Hosted render APIs cost 100 to 300 times more (C2).

**Answers to the owner's literal questions**
- *Best and cheapest way to move the whole workflow to the cloud:* Modal (worker) plus R2 (storage) now; a Cloudflare Workers control plane later.
- *Does Cloudflare offer that?* It can run all of it, but it is not the best render host today (section 0). Use it for the control plane and storage.
- *Work in the same workspace?* Yes: Claude Code on the web (cloud container plus repo plus Claude, usable from a phone). GitHub Codespaces is the alternative. Cloudflare has no IDE (C1). Keep **development and production separate**: the agent can test-render in its session, but production jobs run on Modal.

---

## 3. Staged migration from the current Python CLI

| Stage | What | Exit criterion | Effort |
| --- | --- | --- | --- |
| **0. Seams (local)** | Split `make_video` into stage functions with file contracts; an artifact store interface (local dir or S3/R2); `job.json`; idempotent stages keyed by hash; `--from-stage` and re-render from an edited `plan.json`; workspace config (playbook, brand, voice, lexicon); R8 fixes; pinned model IDs. All tests pass using fakes plus one contract test per stage | The same video renders from `job.json`; a crash resumes without new LLM calls | M (2 to 4 agent-days) |
| **1. Cloud worker, tenant #1** | A Dockerfile with the Kokoro model and fonts built in; `modal deploy`; outputs to R2 with presigned links; trigger from a phone (Modal endpoint, or a Claude Code session); optional cron; notifications; GitHub Actions for CI/deploy only | One full job runs with the owner's PC off; cost recorded per job | S to M (1 to 3 days); owner opens Modal and Cloudflare accounts (a card may be needed) |
| **2. Quality and proof** | Round-1 and round-2 quality items (roadmap 4 to 10); pilot and first 6 to 12 videos on the owner's channel; then 3 to 5 concierge partners, each a hand-configured workspace, with videos delivered as packages | Pilot passes the rubric; at least 3 partners pay or commit at a stated price | the bulk of the work |
| **3. Self-serve v1** (only if Stage 2 passes) | Cloudflare Workers API and dashboard (script editor, video preview, approve or reject), auth, D1 or Postgres, merchant-of-record billing, quotas and per-channel caps, privacy policy, terms, DMCA and abuse process; apply for Pexels unlimited; Google OAuth verification (`youtube.upload` is probably *sensitive*, not restricted; verify) | First unassisted paying signup | L (3 to 6 weeks) plus owner compliance tasks |
| **4. Scale and bulk** | Batch API with queue fan-out, Modal concurrency (Team plan when over 250 containers), the API audit and quota extension for upload, multi-language, Shorts variants | Upload quota granted; margins hold | L |

---

## 4. Rulings (updated for the SaaS scope)

**A. Upload automation vs freeze.**
- *Owner's own channel:* the one-upload private test (OAuth set to In production, a 5-second private video, try to make it public, refresh the token on day 8) is still worth running. If it passes, add a private-upload step for tenant #1. It is now optional, because R2 presigned links already solve phone review.
- *SaaS:* uploading on users' behalf is **out of the MVP**. Quota is per Cloud project, shared by all tenants: about 6 uploads a day if `videos.insert` costs 1,600 units (it may now be 100; conflicting). It needs OAuth verification plus an audit with no service-level guarantee, and it is the feature most likely to get the project revoked. Deliver packages first; add audited upload in Stage 4.
- The old Phase 3 owner dashboard stays dead. A **product** dashboard appears only in Stage 3.

**B. Fuzzy quote repair.** Adopt it, with guards. My round-1 objection is withdrawn on these conditions:
- Ship it together with the narration fact check (numbers, years and units blocking; names a warning; title, thumbnail, description and Shorts text included).
- The multisets of digits, negations, superlatives and capitalised words must match.
- Score of 85 or more within a 0.7 to 1.4 length ratio, snapped to word boundaries.
- At most 3 repairs per script, otherwise regenerate. Log each repair as non-blocking.
- Build claim-first generation into the new writer.

For a SaaS, the fact gate becomes a selling point ("every claim sourced"), which raises its priority.

**C. Cadence.** Own channel: no cadence until the pilot passes. Then weekly while the quality gate holds, every two weeks when it doesn't, never more than weekly, aiming for 10 to 12 minutes. Under the 8,000 h bar this means about 100k to 120k long-form views in 365 days, realistically from 1 or 2 breakouts. My judgement: a 10 to 25% chance within 24 months if the format works. SaaS: default per-channel caps (for example at most 1 long video and 3 Shorts a day), review required, no auto-publish.

**D. Claude terms vs quality, and the fallback.**
- *Tenant jobs:* API keys only. Subscription OAuth for a product is excluded by Anthropic's terms (R2 verified the "products should use API keys" text; C3 reports a stronger "not permitted" wording).
- *Owner's own channel:* writing scripts inside Claude Code sessions remains ordinary first-party use. No subscription token in production infrastructure, ever.
- *Default tenant writer:* paid Gemini Flash-class (about $0.03 per video), with a Claude API Sonnet-class model as a premium tier (about $0.2 to $0.3). Benchmark both on the rubric before setting prices. Checker always from a different model family. Fallback chain on errors: other paid model, then Flash-Lite. The free tier is never used for customer data.

**E. Other.** Use R4's visual mix (at least 60% non-stock, no loops, at least one non-stock shot every 15 s). Maps and data visuals also scale without stock-API rate limits, which matters more for a SaaS. Skip CLIP and the concat fix. Burned captions only on Shorts. `altered_or_synthetic` false unless realistic AI imagery is used. Tax-treaty conflict: I believe a US–Bangladesh treaty exists at about 10% on royalties (R1 says none, so 30%); verify. Licences: espeak-ng and x264 (GPL) are fine for a hosted service with no distribution. Wikipedia CC BY-SA needs attribution per video; claim-first generation (facts plus citation, original wording) reduces share-alike exposure.

---

## 5. Final roadmap, re-ranked for the SaaS goal (12 items)

| # | Item | Who | Effort | Impact |
| --- | --- | --- | --- | --- |
| 1 | **Owner decisions:** answer the 3 questions (section 7); accept the stage gates; watch the existing video in full (10 min) | Owner | S | Gating: decides SaaS vs channel-first |
| 2 | **Stage 0 seams:** job spec, idempotent stage contracts, artifact store (local or R2), per-workspace config, re-render from any stage, R8 fixes, pinned models | Build | M | High: foundation for cloud, editing and tenancy |
| 3 | **Stage 1 cloud worker:** Docker image, Modal deploy, R2 outputs and presigned phone previews, notifications, CI/deploy on Actions, rendering moved off Actions | Build; owner opens accounts | S–M | High: meets "can't run locally" |
| 4 | **Research input:** full Wikipedia articles chunked and ranked (BM25), base library (UNCTAD, Wikidata, PortWatch), trafilatura, attribution | Build | S–M | High |
| 5 | **Claim-first beat writer** behind the provider interface, with per-job cost ledger; API-key providers for tenants; Claude Code session path for tenant #1 | Build | M | Very high |
| 6 | **Fact gate v2** plus guarded repair (ruling B) | Build | S–M | High: a selling point |
| 7 | **Audio master:** one narration WAV, -14 LUFS, 48 kHz, Kokoro timestamps, per-workspace lexicon, optional music | Build | S–M | High |
| 8 | **Visual system v1:** route maps (from `routeanim.py`), data cards, stills, multi-shot stock with shared cache and rate limits, credits; brand kit per workspace | Build | M–L | Very high: the differentiator |
| 9 | **Packaging:** 3 thumbnails, title options, `description.txt` with chapters, `.srt`, encode settings | Build | S–M | High |
| 10 | **Pilot on tenant #1:** topic from an outlier shortlist, packaging first, script and video review states, rubric, hand publish; then 6 to 12 videos with monthly decision rules; optional private-upload test | Owner + Build | M | Very high: proof and marketing asset |
| 11 | **Concierge design partners (3 to 5):** hand-configured workspaces, packages delivered, price test; include the B2B logistics hypothesis | Owner (sales, 2 to 4 h a week) + Build | M | Very high: the SaaS go/no-go |
| 12 | **Self-serve SaaS v1** (only if #11 passes): Cloudflare control plane, auth, billing via a merchant of record, quotas and caps, legal pages, Pexels unlimited, OAuth verification | Build + Owner | L | Conditional |

After the top 12: purpose-written Shorts, the topic engine as a product feature, batch API and bulk, audited upload, multi-language versions.

Dropped: GitHub Actions rendering, GitHub Models, free Gemini for customer data, subscription tokens in infrastructure, the owner-only Cloudflare dashboard, comment bots, auto-publish, CLIP, the concat fix, "bulk" marketing.

---

## 6. Challenges to the coordinator's five implications

1. **GitHub Actions:** agree. Add: move off it *now*, even for tenant #1. The terms limit Actions to work on the software project itself, and Modal is $0 at this volume anyway. Fallback if no card can be used: keep Actions for tenant #1 only, at low volume, temporarily.
2. **Claude OAuth:** agree for tenants. But it doesn't force paid Claude everywhere: tenant #1 can keep using sessions, and paid Gemini Flash may be good enough as the default. Decide by rubric benchmark, not brand.
3. **Multi-user upload:** agree, and go further: drop it from the MVP. It is a quota bottleneck shared by all tenants and a single point of failure for revocation.
4. **Stock terms:** agree. Add that the map and data system is the structural fix (no third-party rate limits, less "generic").
5. **Inauthentic-content policy:** agree it is the crux. Add three blockers the list misses: **owner time**, **money rails from Bangladesh**, and **no proof of output quality yet**. Also add the B2B angle, which sidesteps the YPP risk entirely.

---

## 7. Three questions the owner must answer before any build starts

1. **Customer and evidence:** "Who exactly pays, for what, and how much? Do you have 3 to 5 named people or companies who would pay now? Is your own channel still a goal, as tenant #1 and proof?" With no named customers, Stages 0 to 2 come first, and SaaS features wait.
2. **Time:** "A SaaS needs weekly hours for support, sales and compliance. How many hours a week will you (or a partner) commit for the next 6 to 12 months? Is 'little time' still true?" If yes, stay channel-first with multi-tenant-ready architecture only.
3. **Money rails:** "Can you pay foreign cloud and API bills in USD (an international or virtual card), and receive customer payments (Lemon Squeezy, Paddle, or a US LLC)? Is a spend of $5 to $50 a month acceptable now, ending the $0 rule?" This decides Modal vs a GitHub Actions stopgap, and paid vs free LLMs.

Ask soon, but not blocking: your Claude plan tier; whether you live near a port or river for original footage; whether the YouTube channel exists.

## 8. Verify before relying on it
Modal Starter credit and card requirement from Bangladesh. Cloudflare Containers egress and run-duration behaviour. The `videos.insert` unit cost and private lock. The `youtube.upload` scope class. Current paid Gemini and Claude per-token prices. Lemon Squeezy's status (Stripe-owned) and its BD payouts. The US–Bangladesh treaty rate. Kokoro speed on a Modal 2-core container (a 5-minute smoke test in Stage 1).
