# C1: Can Cloudflare host the whole youtube-autopilot workload? (researched 2026-11-26)

Method note: developers.cloudflare.com, blog.cloudflare.com and cloudflare.com were blocked by the sandbox proxy (HTTP 403), so nothing was read directly from official pages. Every fact below comes from WebSearch snippets of those pages or from third-party pages. Tags:
- OFFICIAL-SNIPPET = a search result quoting an official Cloudflare URL (I could not open the full page).
- REPORTED = third-party blog, aggregator or unconfirmed.
Re-verify prices on the live pages before committing. I did not read the repo files; the workload facts come from the task brief.

## 1. Cloudflare Containers
Status: GA since 2026-04-13, together with the Sandbox SDK, on Workers Paid. OFFICIAL-SNIPPET: https://developers.cloudflare.com/changelog/post/2026-04-13-containers-sandbox-ga/ . (Some docs llms-full pages still say "Beta"; they are stale.)

Instance types (OFFICIAL-SNIPPET, https://developers.cloudflare.com/containers/pricing/):

| Type | vCPU | Memory | Disk |
|---|---|---|---|
| lite | 1/16 | 256 MiB | 2 GB |
| basic | 1/4 | 1 GiB | 4 GB |
| standard-1 | 1/2 | 4 GiB | 8 GB |
| standard-2 | 1 | 6 GiB | 12 GB |
| standard-3 | 2 | 8 GiB | 16 GB |
| standard-4 | 4 | 12 GiB | 20 GB |

- Custom types go up to the same maximum (4 vCPU, 12 GiB, 20 GB), with at least 3 GiB per vCPU. Changelog: https://developers.cloudflare.com/changelog/post/2025-09-24-higher-container-resource-limits (OFFICIAL-SNIPPET). The same figure appears in toolbistro (REPORTED).
- Maximum instance size is 4 vCPU / 12 GiB / 20 GB. This is enough for the pipeline; Kokoro on CPU plus FFmpeg fits in 12 GiB.
- Account-wide concurrent limits (limits.mdx on GitHub, plus a tweet from Ashley Peacock, early 2026): 6 TiB memory, 1,500 vCPU, 30 TB disk. That works out to about 15,000 lite, 6,000 basic, or more than 1,000 larger instances. The changelog says "thousands of containers concurrently". The limits page also states 50 GB total image storage per account. OFFICIAL-SNIPPET: https://github.com/cloudflare/cloudflare-docs/blob/production/src/content/docs/containers/platform-details/limits.mdx
- Image size is limited by the instance disk (a 2 GB max cited by ubitools is a stale beta figure). A 1 GB torch image plus a 330 MB baked-in model fits a 20 GB disk. Bake the model into the image, because Hugging Face is slow and the disk is ephemeral.
- Max run duration: I found no documented hard cap. Containers are not guaranteed to live forever: on a rollout or host event they get SIGTERM, then up to 15 minutes before SIGKILL (OFFICIAL-SNIPPET: https://developers.cloudflare.com/containers/platform-details/architecture/). The idle timer `sleepAfter` defaults to 10 minutes (beta docs). Jobs must be idempotent and checkpoint to R2.
- Cold start: "often 1-3 s" per the lifecycle page. A big image will take longer on the first pull to a location (REPORTED: it can be tens of seconds). Disk is ephemeral and resets on every sleep.
- Pricing (OFFICIAL-SNIPPET, https://developers.cloudflare.com/containers/pricing/):
  - Included in Workers Paid ($5/mo): 25 GiB-hours memory, 375 vCPU-minutes, 200 GB-hours disk.
  - Overage: $0.0000025 per GiB-second memory, $0.000020 per vCPU-second, $0.00000007 per GB-second disk.
  - CPU is billed on active use only (since GA). Memory and disk are billed on provisioned size while the instance is awake.
  - Free accounts get no containers.
- Egress: I could not verify the Containers egress rates. They were reported as per-GB regional rates with a monthly allowance (about 1 TB in NA/EU), and I did not confirm that. Outputs go to R2, which has no egress fee, so the exposure is small. The 250 MB of output uploaded per video is inbound to R2.
- Can it run Python + PyTorch CPU + FFmpeg for 5-15 min? Yes: it is a normal Dockerfile (linux/amd64). Drive it from a Worker/Durable Object via the Container class (`getContainer(...).fetch()`).
  - A 15-min request held open through a Worker is the awkward part. Better to start the job, return, and have the container PUT its results to R2 and POST a callback, with a Workflow step polling or waiting for an event.

Cost per video, 1 container at 4 vCPU x 10 min (600 s) in the worst case of 100% CPU:
- CPU: 4 x 600 x 0.00002 = $0.0480
- Memory: 12 x 600 x 0.0000025 = $0.0180
- Disk: 20 x 600 x 0.00000007 = $0.0008
- Total about $0.067 per video. At the measured 3.2 min on 4 cores plus about 0.5 min of overhead, the real cost is about $0.02-0.03. The task's 10-minute figure is a safe ceiling.
- The monthly allowance covers about 9 worst-case videos' CPU (375 / 40 vCPU-min).

## 2. Sandbox SDK
- It is a TypeScript SDK (`@cloudflare/sandbox`) layered on Containers and Durable Objects. It gives an AI agent or user a persistent Linux sandbox with exec, a file API, background processes, a PTY terminal, a code interpreter, snapshots, and secure credential injection via an egress proxy. GA on 2026-04-13 (InfoQ https://www.infoq.com/news/2026/04/cloudflare-sandboxes-ga/ ; blog https://blog.cloudflare.com/sandbox-ga/ ; REPORTED).
- Pricing: the SDK is free; you pay Containers rates (REPORTED).
- Fit: it is built for agent code execution, not batch rendering. For a fixed pipeline, plain Containers are simpler and cheaper. There are no GPUs. Third parties report session-length cautions (a 30-min cap in one comparison, conflicting with others); I could not confirm either.
- Use it only if tenants will run untrusted or user-supplied code.

## 3. Orchestration: Workflows, Queues, Cron, Durable Objects
- Workflows (GA): durable steps with automatic retries and sleeps. Wall time per step is unlimited; CPU time per step is 30 s default, configurable up to 5 min on Paid. A non-stream step result is capped at 1 MiB. Instances waiting or sleeping don't count toward concurrency. 10,000 steps per Workflow on Paid is REPORTED (https://developers.cloudflare.com/workflows/reference/limits, OFFICIAL-SNIPPET for CPU limits).
- Pricing: Workers-style CPU ($0.02 per million CPU-ms, $0.30 per million requests, $0.20 per GB-month state; OFFICIAL-SNIPPET on the pricing page). Per-step billing was introduced around 2026-08-10: 500k steps included, $0.80 per extra 100k (REPORTED, https://bex.co/blog/2026/08/17/cloudflare-workflows-per-step-billing-orchestration-meter and grn.dk). At about 10 steps per video this is negligible.
- Queues: 1M operations per month included, then $0.40 per million (OFFICIAL-SNIPPET, https://developers.cloudflare.com/workers/platform/pricing/). Use for bulk fan-out with a consumer concurrency cap.
- Durable Objects (SQLite-backed): 1M requests per month included then $0.15 per million; 400k GB-s included then $12.50 per million GB-s; storage billed since 2026-01-07 at $0.20 per GB-month beyond 5 GB (OFFICIAL-SNIPPET). Use one DO per tenant as a concurrency gate and counter (e.g. max N running jobs per tenant).
- Cron Triggers: free, for scheduled bulk jobs.
- Verdict: well suited to a multi-step pipeline with retries and per-tenant concurrency.

## 4. Storage, DB, hosting, auth
- R2: Standard $0.015 per GB-month (10 GB free), Class A $4.50 per million (1M free), Class B $0.36 per million (10M free), no egress fees; Infrequent Access $0.01 per GB-month with a 30-day minimum. OFFICIAL-SNIPPET: https://developers.cloudflare.com/r2/pricing . Presigned URLs work through the S3-compatible API (training knowledge, not re-verified here). Lifecycle rules can auto-delete old renders.
- D1: since 2026-09-01 free accounts hard-fail once they exceed the daily limits of 5M rows read, 100k rows written, 5 GB storage (per account). Also a 50 MB maximum query result size since 2026-11-04. OFFICIAL-SNIPPET: https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/ . On Workers Paid the overage is billed instead of failing. A SaaS should be on Paid anyway (needed for Containers).
- KV: fine for config and session caching (not re-researched).
- Hyperdrive: free on both plans; only needed if you keep Postgres elsewhere. OFFICIAL-SNIPPET: https://developers.cloudflare.com/hyperdrive/platform/pricing
- Dashboard: Workers with static assets (Pages is being folded into Workers) works well for an SPA plus API.
- Auth: Cloudflare Access (free under 50 users, $7 per user per month beyond that) is for employees and partners, not for end-customer sign-up. For SaaS tenants use Clerk, Auth0 or WorkOS, or self-hosted Better Auth on D1. My conclusion is an inference; the search returned nothing on Clerk/Auth0 with Workers.

## 5. Workers AI and AI Gateway
- TTS models in the catalog (OFFICIAL-SNIPPET, https://developers.cloudflare.com/workers-ai/models/ and the changelog): MeloTTS (planned deprecation 2026-11-20, so effectively gone), Deepgram Aura-1 ($0.015 per 1k characters) and Aura-2 en/es ($0.030 per 1k characters), plus partner models MiniMax speech-02/2.6/2.8, Inworld TTS and gemini-3.1-flash-tts. I did not find prices for the MiniMax, Inworld or Gemini entries.
- Kokoro is not in the catalog (I found no listing).
- Cost comparison for a ~7-min script, roughly 6,000 characters: Aura-2 is about $0.18; Aura-1 about $0.09; Kokoro self-hosted is about $0.01 of CPU. So Workers AI TTS is 10-20x more expensive than self-hosting but removes about 1 GB of PyTorch and about 1 minute of CPU per video. Aura-2 quality is generally rated higher than Kokoro (REPORTED, benchmarks not verified). It can replace Kokoro if quality matters more than per-video cost.
- LLMs: billed at $0.011 per 1,000 Neurons, with per-token prices shown per model. Examples: Llama 4 Scout 17B $0.27 in / $0.85 out per million tokens; GLM $1.40 / $4.40 (OFFICIAL-SNIPPET on https://developers.cloudflare.com/workers-ai/platform/pricing/). Open-weight models are cheap but weaker than Claude/Gemini at scripting; keep Claude or Gemini for scripts.
- AI Gateway: proxies to Anthropic, Google and others, with caching, rate limiting, logging and per-key controls; free core features (training knowledge, not re-verified). A good fit for per-tenant limits and cost logging.

## 6. Stream and Media Transformations
- Stream: hosting and delivery only. $5 per 1,000 minutes stored and $1 per 1,000 minutes delivered, with encoding included (OFFICIAL-SNIPPET, https://www.cloudflare.com/pricing.md). It does not render or composite. It is useful only if you want a streaming player; YouTube is the actual destination.
- Media Transformations: URL-based resize, clip, still-frame and audio extraction, billed at $0.50 per 1,000 unique transformations, first 5,000 free (REPORTED; the $0.50 figure comes from older pages). No concatenation or compositing, so it cannot replace FFmpeg renders.

## 7. Dev workspace
No. Cloudflare has no hosted IDE where you code and run in the same place. What exists:
- Cloudflare OS: an early-access agent workspace for documents and apps (https://github.com/cloudflare/cloudflare-os). It is not a developer IDE.
- Sandbox SDK / Containers could host a self-built code-server, which is DIY.
- Workers Builds is a CI service only (training knowledge).
Use GitHub Codespaces, Gitpod or a plain VS Code remote for development.

## 8. Verdict
Can the whole pipeline run on Cloudflare? Yes, technically. Containers GA (4 vCPU / 12 GiB / 20 GB) can run the Python + PyTorch + FFmpeg image, with Workers, Workflows, Queues, DO, R2, D1 around it. It is not the cheapest or simplest fit for the render step, and several limits are unconfirmed.

Fits well:
- API, dashboard, auth glue, orchestration, queues, per-tenant gates, R2 storage with zero egress, AI Gateway.

Fits less well:
- Long CPU renders on a platform where the container can be recycled mid-job. You must make steps idempotent and checkpoint.
- Rendering at 4 vCPU only, no larger instance. A 4-vCPU job may take 4+ minutes, not the 3.2 on a PC with turbo clocks.
- Cold-start image pulls with a roughly 1.5 GB image.
- Container egress and the other unverified numbers above.

Cheaper alternatives for the render step only: Hetzner/spot VMs, Modal, Fly Machines, AWS Batch on Fargate Spot, which would pair with Cloudflare R2/Workers for the rest. Not researched in this task.

Reference architecture:
1. Dashboard on Workers (static assets) behind Clerk/Auth0.
2. API Worker: validate the tenant and create a job row in D1.
3. A per-tenant Durable Object enforces the concurrency limit and quota.
4. A Workflow runs the steps:
   1. fetch sources (Worker)
   2. LLM call(s) via AI Gateway
   3. TTS (container, or Aura-2 via Workers AI)
   4. clip download to R2
   5. render in a Container (standard-4), writing outputs to R2
   6. a final notify step with the signed R2 URL
5. Queue plus Cron for bulk generation and scheduled batches.
6. R2 lifecycle rule deletes renders after N days.

Monthly cost (container at the worst-case $0.067 per video; LLM $0.05 per video, external; R2 retains outputs for 1 month at 250 MB each; Workers Paid $5 base; Workflows/Queues/DO/D1 within included amounts, which is an assumption):

| Videos per month | Compute | R2 | LLM | Base | Total |
|---|---|---|---|---|---|
| 10 | $0 (inside allowance) | $0 | $0.5 | $5 | about $6 |
| 100 | about $4 (after allowance) | $0.2 | $5 | $5 | about $15 |
| 1,000 | about $64 | $3.75 | $50 | $5 | about $125 |

Realistic render times of 3-4 min would cut the compute line by about 60%. Add Clerk/Auth0 (free tiers to roughly 10k MAU) and any Aura-2 TTS ($0.18 per video, so $180 at 1,000).

## Sources
- https://developers.cloudflare.com/changelog/post/2026-04-13-containers-sandbox-ga/
- https://developers.cloudflare.com/containers/pricing/
- https://developers.cloudflare.com/containers/platform-details/architecture/
- https://github.com/cloudflare/cloudflare-docs/blob/production/src/content/docs/containers/platform-details/limits.mdx
- https://developers.cloudflare.com/changelog/post/2025-09-24-higher-container-resource-limits
- https://blog.cloudflare.com/sandbox-ga/ , https://www.infoq.com/news/2026/04/cloudflare-sandboxes-ga/
- https://developers.cloudflare.com/workers/platform/pricing/ , https://www.cloudflare.com/pricing.md
- https://bex.co/blog/2026/08/17/cloudflare-workflows-per-step-billing-orchestration-meter
- https://developers.cloudflare.com/r2/pricing
- https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/
- https://developers.cloudflare.com/workers-ai/models/ , https://developers.cloudflare.com/workers-ai/models/aura-2-en/ , https://developers.cloudflare.com/workers-ai/models/melotts/
- https://developers.cloudflare.com/workers-ai/platform/pricing/
- https://developers.cloudflare.com/stream/pricing , https://developers.cloudflare.com/stream/transform-videos/
- https://github.com/cloudflare/cloudflare-os
- https://www.toolbistro.com/radar/cloudflare-containers-pricing
