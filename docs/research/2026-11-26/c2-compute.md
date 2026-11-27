# C2: Cheapest cloud compute for video render jobs (research date 2026-11-26)

Tag key: VERIFIED = read from the official page this session. REPORTED = third-party or search snippet. MODEL = my own arithmetic. MEMORY = from background knowledge, not checked this session.

Access caveat: the sandbox proxy blocked nearly every vendor domain (aws, fly.io, hetzner, oracle, runpod, render, railway, azure, shotstack, remotion, docs.github.com, cloud.google.com via curl). Only modal.com and raw.githubusercontent.com were fetchable. Most figures are therefore REPORTED. Re-check them before committing.

## 0. Cost model used

Per video (7-min 1080p plus 2-3 Shorts), assumed job shape: 4 vCPU, 8 GiB RAM, about 4 min wall time including image start. That is about 16 vCPU-min (0.27 vCPU-h) and 0.53 GiB-h. It is slightly above the user's 10-15 vCPU-min estimate, to allow for cold start. Output is 250 MB, so 2.5 TB per month at 10k videos.

The user's own measurement (3.2 min on 4 cores) is the anchor. A public Kokoro benchmark (REPORTED, https://raw.githubusercontent.com/gauravvij/kokoro-tts-vs-supertonic-3-tts/main/results/benchmark_report.md) shows CPU real-time factor of about 0.66, so CPU is not a bottleneck for TTS.

## 1. Provider facts

### Modal (best fit)
- VERIFIED, https://modal.com/pricing:
  - CPU is $0.0000131 per core-second, where one core equals 2 vCPU. That is about $0.047 per core-h, or about $0.0236 per vCPU-h.
  - Memory is $0.00000222 per GiB-s, about $0.008 per GiB-h.
  - T4 is $0.000164/s ($0.59/h). L4 is $0.000222/s ($0.80/h). A10 is $0.000306/s.
  - Starter plan: $0/month plus compute, with **$30/month free credit**, 3 seats, **250 containers + 10 GPU concurrency**, 1 TiB/month free egress. Egress beyond the included amount is $0.04/GiB.
  - Team plan: $250/month, $100 credit, 10,000 containers, 10 TiB egress.
- REPORTED, https://modal.com/docs/guide/timeouts: default timeout 5 min, extendable to 24 h per call. Cold starts are reduced by keeping warm containers (min_containers) or memory snapshots (https://modal.com/docs/guide/cold-start).
- Custom container images are supported (Dockerfile-style or registry image). MEMORY.
- Cost per video: 2 cores x 240 s x 0.0000131 = $0.0063, plus 8 GiB x 240 s x 0.00000222 = $0.0043. Total is **about $0.0105** (MODEL).
- Free $30 covers about 2,800 videos per month on compute alone.
- Ops effort: low. Python decorators, no cluster.

### Google Cloud Run Jobs
- REPORTED (Cloud Run pricing snippets, https://cloud.google.com/run/pricing):
  - Jobs are billed at $0.000018 per vCPU-s and $0.000002 per GiB-s (Tier 1, us-central1).
  - Free tier is 240,000 vCPU-s and 450,000 GiB-s per month.
  - Billing runs for the instance lifetime, with a 1-min minimum.
- The 24h-versus-168h task timeout was not confirmed. Check docs. Parallel tasks per job are supported (MEMORY).
- Cost per video: 960 vCPU-s x $0.000018 plus 1920 GiB-s x $0.000002 = **about $0.021**. The free tier covers about 230 videos (memory is the binding limit).
- Egress to the internet is MEMORY only: about $0.12/GB premium tier, i.e. about $0.03 per 250 MB video, more than the compute cost. Serve downloads from Cloudflare R2 or similar instead.
- Ops effort: medium (GCP project, Artifact Registry, IAM, Pub/Sub or Cloud Tasks).

### AWS
- Lambda: 15 min and 10 GB max (as stated in the task), container images up to 10 GB (MEMORY).
  - Price is about $0.0000167/GB-s x86 and $0.0000133 ARM, with a free tier of 400k GB-s (MEMORY, not confirmed).
  - 10 GB x 180 s is about $0.025-0.030 per video.
  - The 15-min cap is tight for 7-min video plus Shorts if CPU is slow. Ephemeral storage is 10 GB max.
- Fargate:
  - REPORTED, https://aws.amazon.com/fargate/pricing/: example us-east-1 Linux/ARM rates $0.0000089944 per vCPU-s ($0.0324/h) and $0.0000009889 per GB-s.
  - On-demand x86 is about $0.0405 per vCPU-h (REPORTED, older source).
  - Spot is up to 70% cheaper, with a 2-min interruption notice (REPORTED, AWS docs).
  - Cost per video: on-demand about $0.013, Spot about $0.005-0.006 (MODEL, Spot rate unconfirmed).
  - Startup is 30-90 s (image pull). No free tier.
- AWS Batch on Fargate or EC2 Spot: same compute prices, no extra charge for Batch, but more setup.
- Egress is MEMORY only: $0.09/GB, about $0.0225 per video.
- Ops effort: medium-high.

### Fly.io Machines
- REPORTED, https://fly.io/docs/about/pricing/ and https://fly.io/pricing-update/ (new pricing effective 2026-10-01, Machine CPU unchanged):
  - shared-cpu-4x 1GB is $0.0122/h.
  - performance-2x 4GB is $0.0917/h (about $0.046 per vCPU-h).
- Billed per second. Machines start in about a second when stopped (MEMORY). Machines API gives per-job spawn.
- Cost per video: about $0.01-0.02 (MODEL). Shared CPUs are throttled under sustained load, so use performance for FFmpeg.
- Egress is about $0.02/GB (MEMORY). Max duration is effectively unlimited. Concurrency limits depend on org quota.
- Ops effort: medium (flyctl, your own queue).

### Hetzner Cloud
- REPORTED. Hetzner raised prices twice in 2026 (April 1, about +33%; June 15, shared CX/CAX +30-38%, CPX and CCX more than doubled).
  - Sources: https://northflank.com/blog/hetzner-cloud-server-price-increases, https://betterstack.com/community/guides/web-servers/hetzner-cloud-review/, https://hokai.io/hub/services/hetzner
- June 2026 prices (Germany/Finland, excl. VAT, sources vary by IPv4 inclusion):
  - CX23 about EUR 5.49.
  - CX33 (4 vCPU / 8 GB shared) EUR 8.49-8.99.
  - CX43 (8 vCPU / 16 GB) EUR 15.99-16.49.
  - CAX21 (4 Arm / 8 GB) EUR 10.49-10.99.
  - CCX13 (2 dedicated vCPU) about EUR 42.99.
  - Traffic: 20 TB included, then EUR 1/TB.
- That is about EUR 2.1 per vCPU-month shared (about EUR 0.003 per vCPU-h at full utilisation) and about EUR 21 per vCPU-month dedicated.
- Warning: one source says new-server orders were restricted since 26 June 2026 and some types sold out. Verify availability in the console.
- Hourly billing allows ephemeral burst workers, but you build the queue, autoscaler and image deploy yourself (no job-runner product).
- One CX33 fits about 13,000 jobs per month theoretically (4 vCPU, 3.2 min each), but runs one job at a time, so 100 jobs take about 5.3 h.
- Cheapest by far at scale. Ops effort is high. Reliability is single-VM unless you add more.

### Railway
- REPORTED (via a Fly.io comparison page, https://fly.io/learn/paas-pricing-compared/): about $20 per vCPU-month and $10 per GB-month, billed on usage per second, plus $5 (Hobby) or $20 (Pro) plan fee.
- That is about $0.027 per vCPU-h and $0.0137 per GB-h. Cost per video is about $0.015 (MODEL).
- No native batch job runner; cron services only. Egress is about $0.05/GB (MEMORY). Ops effort: low-medium, weak for bursts.

### Render
- REPORTED (https://render.com/pricing.md and summaries): cron jobs are billed per second by instance size, from $0.00016/min (0.5 CPU / 512 MB) to $0.02315/min (8 CPU / 64 GB). $1 monthly minimum per cron job.
- Cost per video: roughly $0.008-0.012 (MODEL, mid-size instance price not confirmed).
- Cron jobs are schedule-oriented, not an on-demand job queue. Ops effort: low, but a poor fit for API-triggered bursts.

### Azure Container Apps jobs
- VERIFIED by search snippet of the Microsoft billing doc (https://learn.microsoft.com/azure/container-apps/billing): free monthly grant 180,000 vCPU-s and 360,000 GiB-s per subscription. Jobs are billed only while executions run. No request charges.
- The USD per-second rate was not retrieved. MEMORY: about $0.000024 per vCPU-s, about $0.000003 per GiB-s. That implies about $0.029 per video, with about 187 videos free.
- Egress is about $0.087/GB after 100 GB (MEMORY). Ops effort: medium.

### Oracle Cloud Always Free
- REPORTED. The premise (4 ARM cores / 24 GB) appears **outdated**: reports from June-July 2026 say Ampere A1 free allowance was halved to 2 OCPU / 12 GB.
  - Sources: https://www.linuxtoday.com/blog/oracle-quietly-cuts-free-tier-ampere-a1-resources-in-half/, https://infoq.com/news/2026/07/oracle-cloud-free-tier-limits/
- Oracle's own doc page snippet still shows the old 4 OCPU / 24 GB figure (https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm), so sources conflict. No primary announcement was found.
- Reports say instances over the new limit are disabled, then deleted after 30 days unless upgraded.
- Idle reclaim rule (REPORTED from Oracle docs): instances with 95th-percentile CPU under 20% over 7 days may be reclaimed. That fits a bursty render box badly.
- Persistent "out of host capacity" errors are widely reported.
- Verdict: not reliable enough for a paying SaaS. Fine for a hobby fallback.

### RunPod serverless and Vast.ai (GPU)
- RunPod serverless is billed per second (REPORTED, https://docs.runpod.io/serverless/pricing). The 24 GB class (L4/A5000/3090) is listed at about $1.10/h. An older source gives T4 at about $0.40/h (probably stale).
- Vast.ai: RTX 4090 from $0.27 per h, median about $0.50 per h (REPORTED, https://markaicode.com/pricing/vast-ai-pricing/, 2026-11-16). It is a marketplace where each host sets price and reliability. Instances are billed per second, but there is no serverless autoscaler by default and interruptions vary.
- Ops effort: medium-high for Vast, medium for RunPod.

## 2. (a) Does GPU make Kokoro + NVENC cheaper per video?

Probably not.
- Kokoro is 82M parameters and already runs faster than real time on CPU (RTF about 0.66 in the reported benchmark). GPU speeds the TTS stage, but TTS is only part of a 3.2-min job.
- NVENC encodes 1080p much faster than libx264, but a typical overlay/subtitle/filter chain stays on CPU. NVENC also needs a higher bitrate for equal quality (MEMORY), so files grow or quality drops.
- Price check on Modal (VERIFIED rates, MODEL job time): T4 at $0.59/h for about 2 min is about $0.020, plus CPU about $0.003-0.005. That is about $0.025 per video versus about $0.0105 on CPU. L4 is more expensive still, and GPU containers carry a larger image (CUDA PyTorch, several GB versus 1-1.5 GB).
- GPU wins only if wall-time latency matters, or if filters are moved to the GPU. The cost advantage would need the job to drop under about 1 min.
- I found no measured GPU RTF for Kokoro (the sources only make qualitative claims). Benchmark on your own pipeline before deciding.
- Recommendation: stay on CPU for stages 1 and 2.

## 3. (b) GitHub Actions as compute backend for a commercial SaaS

Not allowed in practice. VERIFIED from the official docs source file https://raw.githubusercontent.com/github/docs/main/content/site-policy/github-terms/github-terms-for-additional-products-and-features.md (published at https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features), "Actions" section:

> "Additionally, regardless of whether an Action is using self-hosted runners, Actions should not be used for: ... Any activity that places a burden on our servers, where that burden is disproportionate to the benefits provided to users (for example, don't use Actions as a content delivery network or as part of a serverless application, but a low benefit Action could be ok if it's also low burden); or If using GitHub-hosted runners, any other activity unrelated to the production, testing, deployment, or publication of the software project associated with the repository where GitHub Actions are used."

Plus: "Misuse of GitHub Actions may result in termination of jobs, restrictions in your ability to use GitHub Actions, disabling of repositories created to run Actions ..., or in some cases, suspension or termination of your GitHub account."

Reading: rendering customers' videos on GitHub-hosted runners is "unrelated to the production, testing, deployment, or publication of the software project", so it is excluded. A self-hosted runner dodges only the second limb; using Actions as part of a serverless application is still named. Do not build the SaaS on it. Using Actions to build and deploy your own code is fine. (This is a reading of the text, not legal advice.)

## 4. (c) Buy vs build: hosted render APIs

All REPORTED (third-party roundups dated Aug-Nov 2026, e.g. https://autoae.online/blog/creatomate-vs-shotstack-2026, https://www.wireflow.ai/blog/remotion-pricing). Official pages (shotstack.io/pricing, creatomate.com/pricing, remotion.dev/docs/license/pricing) were not reachable.
- Shotstack: about $0.20/min on subscription plans (from $39/mo for 250 min), up to about $0.30/min pay-as-you-go.
- Creatomate: $0.10-0.84/min depending on resolution and fps. About $54/mo for 2,000 credits; the Growth tier is $99/mo for about 700 render minutes.
- Remotion: free for individuals and companies of up to 3 people. Otherwise "Automators" is $0.01 per render with a $100/month minimum, or $25 per seat per month for Creators. Enterprise minimum is $500/month. Remotion Lambda compute is billed by AWS separately (about $0.017 for a 1-min video in their example). Using it means rewriting the FFmpeg pipeline in React/Remotion. Kokoro TTS is still yours to host.
- Per video (about 10 output minutes including Shorts): Shotstack about $2-3, Creatomate about $1-8. That is 100-300x the self-hosted compute cost of about $0.01-0.03. Not competitive for a pipeline already built on FFmpeg. Only worth it to avoid ops work at under 50 videos/month.

## 5. Estimated monthly cost (USD, compute only; egress and storage separate)

Based on per-video costs in sections 0-1 (MODEL). Free tiers netted where noted.

| Option | per video | 10 | 100 | 1,000 | 10,000 |
|---|---|---|---|---|---|
| Modal (CPU) | $0.0105 | $0 (free credit) | $0 | $0 (within $30 credit; gross $10.5) | about $75 net (gross $105) |
| Cloud Run Jobs | $0.021 | $0 | $0 | about $16 | about $205 |
| Fargate Spot | about $0.006 | $0.06 | $0.6 | $6 | $60 |
| Fargate on-demand | about $0.013 | $0.13 | $1.3 | $13 | $130 |
| Lambda (ARM, 10 GB) | about $0.027 | $0 | $0 | about $21 | about $265 |
| Azure Container Apps jobs | about $0.029 | $0 | $0 | about $24 | about $285 |
| Fly Machines (perf) | about $0.012-0.02 | $0.2 | $1.5 | $15 | $150 |
| Railway | about $0.015 | $5 (plan) | $5 | $15-20 | $150 |
| Render cron | about $0.01 | $1-7 | $1-7 | about $10 | about $100 |
| Hetzner CX33 always-on | n/a | about $10 | about $10 | about $10 | about $20-30 (2-3 nodes) |
| Oracle free (if kept) | n/a | $0 | $0 | $0 (risky) | not viable |
| RunPod serverless L4 (GPU) | about $0.037 | $0.4 | $3.7 | $37 | $370 |
| Vast.ai 4090 (GPU) | about $0.015 | $0.15 | $1.5 | $15 | $150 (host risk) |
| Shotstack | about $2-3 | $20-30 | $200-300 | $2-3k | $20-30k |
| Creatomate | about $1-8 | $10-80 | $100-800 | $1-8k | $10-80k |
| Remotion + Lambda | about $0.15-0.2 | $0-100 | $100 | about $150-300 | about $1.6-2.1k |

Remotion row note: AWS render cost plus a $100 minimum licence for companies over 3 people. The Remotion Lambda per-video figure is my guess.

Egress for 250 MB per video: 25 GB at 100 videos, 250 GB at 1,000, 2.5 TB at 10,000.
- Modal: 1 TiB/month free on Starter, then $0.04/GiB (VERIFIED), so about $60 extra at 10k.
- Hetzner: 20 TB per server included.
- GCP/AWS/Azure: about $0.09-0.12/GB if served direct (MEMORY), i.e. $0.02-0.03 per video, which equals or beats compute. So 10k videos adds about $225-300.
- Cheapest pattern: upload outputs to Cloudflare R2 (zero egress fees, MEMORY, not verified this session) or hand over to YouTube immediately, and delete.

## 6. Ranked recommendation

Stage 1 (up to 100 videos/month):
1. **Modal Starter**: $0 in practice (the $30 credit covers about 2,800 videos), per-second billing, 24h timeout, Python-native, bring your container image, 250 container concurrency. Lowest ops. Add R2/S3 for output storage.
2. Cloud Run Jobs: also $0 under the free tier (about 230 videos), but heavier GCP setup and expensive egress if served direct.
3. One Hetzner CX33 (about $10/month fixed): cheapest steady-state, but you run queue, deploys and monitoring, and new-server availability is uncertain after the 2026 price and stock changes.
Avoid: GitHub Actions (terms), Oracle free (reduced and unreliable), GPU (costs more per video), hosted render APIs.

Stage 2 (1,000+ per month, bursty):
1. **Modal** (Starter, or Team at $250/month once you need over 250 concurrent containers or more egress). Scales to hundreds of parallel jobs without capacity planning. About $105/month gross at 10k.
2. AWS Fargate Spot / Batch: cheapest elastic option (about $60 at 10k) but 2-min interruptions need retry logic, plus AWS egress costs and higher ops.
3. Hetzner hourly worker fleet (CX43): lowest unit cost (cents per 100 videos) but you must build the autoscaler. Revisit when volume exceeds about 20-50k videos/month, when the difference becomes hundreds of dollars.

Decision note: at every volume up to 10k, compute is under about $300/month on any serverless option. Egress and engineering time dominate, so pick for ops effort and burst handling, not for the last cent.

## 7. Open items to verify with a networked browser
Hetzner current price list and stock; Cloud Run jobs timeout; Fargate Spot and Lambda exact rates; Azure USD rates; Oracle free-tier allowance; RunPod L4/T4 flex rates; Shotstack, Creatomate and Remotion official pages. Benchmark the real job on Modal CPU and a T4 to replace the MODEL numbers.
