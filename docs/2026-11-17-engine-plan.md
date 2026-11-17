# Engine plan: from "make one video" to a weekly, comment-driven channel

Date: 17 November 2026. Status: **draft, waiting for approval.** Companion to `2026-11-17-quality-plan.md`; replaces Phases 3–6 of `2026-11-16-design-and-action-plan.md` where they differ.

Labels: **(verified)** = checked on the official page on 17 November 2026; **(reported)** = third-party sources only; **(to check)** = must be confirmed in the step that needs it.

---

## 1. Decisions (owner, 17 November 2026)

- **Built side by side with the quality plan**, in this one conversation, alternating: an engine piece while a video renders, then a quality piece. The engine is built *around* the video-maker and does not change it, so the two never clash.
- **Runs in the cloud**, as the friend designed: GitHub makes the videos; Cloudflare stores files and runs the dashboard.
- **GitHub home: the friend's repository** `rrraiyan/youtube-autopilot`. It is **private**, and the owner's GitHub account already has **write access** (verified with GitHub's own tool). The repository is stored as one setting so moving to an own copy later is cheap.
- **Approval on a web dashboard** (phone-friendly), protected by **Cloudflare's email-code login** (you type your email, you get a one-time code).
- **Pace: 1 long video + its 2–3 Shorts a week.**
- **Owner approves every video**; upload to YouTube stays by hand until Google approves the app.
- **Nothing is pushed** to GitHub, and no account is created, without the owner's explicit yes each time.

### What "friend's repo" means in practice (please read)
- Your keys (Gemini, Pixabay, YouTube, Cloudflare) would be stored as secrets **in your friend's repository**. Your friend, as owner, and anyone else with write access can run jobs that use them, though GitHub never shows the key values.
- Your channel's plans, topics and settings live in a project your friend owns. If the friendship or project changes, we move to your own private copy (one setting plus re-adding secrets).
- Private repositories get about 2,000 free job-minutes a month on GitHub's free plan. Precisely: $12 of included compute, about 2,000 minutes on a standard Linux machine (verified, GitHub billing docs; minute figure is a calculation). After that, jobs stop unless a payment method is added (verified).
- **Recommended:** tell your friend before we push anything there.

## 2. What the engine adds — smallest working loop first

```
Topic queue ─▶ weekly job makes the video ─▶ files to storage ─▶ dashboard: approve / reject / note
     ▲                                                                   │
     │                                                                   ▼
Topic suggestions ◀── AI groups comments ◀── read comments ◀── you upload by hand, paste the YouTube link
```

**First version includes:** topic queue (per profile), weekly scheduled job, file storage, dashboard with **Needs attention** and **Approval queue**, paste-back of the YouTube link, comment reader, topic suggestions from comments, failure alerts.

**Later (separate decision each):** channel statistics, trend watch, learning notes from your edits, automatic upload after Google's audit, automatic comment replies (**not decided** — see section 9).

## 3. Where each part lives — free limits (verified on official pages, 17 November 2026)

| Need | Choice | Free allowance |
| --- | --- | --- |
| Making videos on schedule | GitHub Actions (friend's private repo) | about 2,000 min/month; artifact storage 500 MB; cache 10 GB |
| Storing videos | Cloudflare R2 | 10 GB stored, 1 million writes and 10 million reads a month, **no download fees**. Activating R2 needs a "checkout" step; whether it asks for a card is **not stated (to check at sign-up)** |
| Dashboard and its small server | Cloudflare Workers | 100,000 requests a day |
| Records (queue, status, decisions) | Cloudflare D1 | 5 GB; 5 million rows read and 100,000 written a day |
| Login | Cloudflare Access (email code) | Free plan exists; user count and card requirement **not stated (to check)**; friend's design reported 50 users |
| Weekly timer for "is anything overdue?" | Cloudflare Workers scheduled trigger | Availability on the free plan **not stated (to check)**; fallback: GitHub's own scheduled job plus GitHub's failure emails |
| Reading comments | YouTube Data API with a key | 10,000 units a day; about 1 unit per 100 comments (verified quota page); key-only reading **reported** |

**Storage is the tightest limit.** The "before" video was 245 MB; with Shorts, about 300 MB a week. 10 GB holds about 30 weeks if nothing is deleted, so each video's files are **deleted from storage once you confirm the upload**. The quality plan should also cut file size (it is encoded for speed, about 27 MB a minute).
**Fallback if R2 demands a card you don't want to add:** keep files as GitHub job downloads (500 MB limit, about one week's video at a time) until a decision is made.

## 4. The contract between video-maker and engine

The engine only uses the video-maker through this fixed interface, so quality work can change everything inside it:

- **Input:** `python -m autopilot --profile <name> [--url ...] "<topic>"`
- **Exit code:** 0 = clean package; 1 = problems listed in `issues.json`.
- **Output folder:** `out/<topic-slug>/` with `metadata.json` listing **every output file by name and role** (long video, each Short), so the engine never guesses file names (Short names will change in the quality plan).
- **AI-call count and minutes** are reported in `metadata.json`.

## 5. Steps

Each step ends with something to see. **[Ready]** = can start now. **[Waits]** = needs an account or a push you must approve.

| Order | Step | Status |
| --- | --- | --- |
| 1 | Quality Step 1 (visual fix + better Shorts) | Ready |
| 2 | E1 Engine core, offline | Ready |
| 3 | E2 Dashboard, on this PC | Ready (Node.js is installed) |
| 4 | Quality Step 2 (research, story) | Ready |
| 5 | E3 First cloud run | Waits: your yes to push, and keys in GitHub |
| 6 | E4 Storage + dashboard online | Waits: Cloudflare account |
| 7 | Quality Steps 3–4 | Ready |
| 8 | E5 Weekly schedule + alerts | After E3–E4 |
| 9 | E6 Comment loop live | Waits: YouTube channel with published videos + YouTube key |
| 10 | Quality Step 5 (niche test) → pick launch niche | After quality steps |
| 11 | Launch: first real weekly video | After all above |

### E1 — Engine core, offline (Python, no accounts needed)
- **Topic queue** per profile: proposed → approved → made → awaiting approval → published / rejected. Starts with a hand-made list of 10–20 topics per niche (the fallback while the channel has no comments).
- **Run with retries:** if a script fails the checks, retry up to 2 more times, within a budget of about 12 AI calls per video; then mark **Needs attention**. (In the "before" run, 1 of 2 scripts was rejected by the fact check.)
- **Comment grouping:** given comments, the AI groups suggestions ("do Bhutan", "Nepal next") and ranks them by likes; output is proposed topics for your approval.
- All tested offline with fake data, in a new folder so the friend's 88 tests stay untouched.

**Done when:** a dry run shows queue → video → status, and a sample comment set becomes a ranked topic list.

### E2 — Dashboard, running on this PC
- Folder `dashboard/` (separate from the Python program).
- Pages: **Needs attention** and **Approval queue** — play the video and Shorts, read script and sources, see check results; buttons **Approve**, **Reject**, **Add note**.
- After approval: copy-ready title, description and tags, download buttons, and a box to **paste the YouTube link** after you upload.
- Topic page: approve or remove suggested topics.

**Done when:** you click through a real package on this PC from your phone-sized browser view.

### E3 — First cloud run (needs your yes)
- Push the work branch to the friend's repository (separate branch, not their main).
- You add keys as repository secrets (guide in section 8).
- Run the existing "Make video" job once by hand; measure minutes (local took 12.7 minutes; the job's time limit is 60) and check the result.

**Done when:** a video is made in the cloud and its time per video is known.

### E4 — Storage and dashboard online (needs a Cloudflare account)
- The job uploads files **directly** to R2 (not through the dashboard).
- Dashboard and records go to Cloudflare, behind the email-code login.

**Done when:** you approve a cloud-made video from your phone.

### E5 — Weekly schedule and alerts
- Weekly scheduled job takes the top approved topic for the active profile.
- Alerts when: a run fails, a video waits more than 48 hours for you, a free limit nears 80%, or a scheduled run did not happen.
- How alerts reach you: see open decision (section 9).

**Done when:** two weeks run without anyone starting them, and each problem showed up as an alert.

### E6 — Comment loop live (needs a YouTube channel and key)
- After you paste a video's link, the engine reads its comments daily for a week.
- Suggestions go to the topic page for your approval; the next script can mention them ("Many of you asked about Bhutan…").

**Done when:** a topic suggested in comments becomes the next video, with your approval.

## 6. Risks and unknowns

| Item | Status | What we do |
| --- | --- | --- |
| R2 needs a payment card | To check at sign-up | Fallback: GitHub downloads, one week at a time |
| Cloud render time (local 12.7 min) | Unknown | Measured in E3 |
| Access free-plan terms; free scheduled triggers | To check | Fallbacks noted above |
| Keys stored in a repository you don't own | Accepted by owner | Tell the friend; move later if needed |
| A new channel gets few comments | Expected | Hand-made topic list as fallback |
| Gemini daily limit for your key | Unknown | Watch for "too many requests"; add backup AI |
| Monetisation bar reportedly doubling on 1 February 2027 | Reported | Confirm on YouTube's official page before launch |

## 7. What changes in the friend's code

Nothing in the existing video-maker for E1–E2. Additions: a new engine module and tests, the `dashboard/` folder, and a new weekly job file. The existing "Make video" job gains a storage upload step in E4.

## 8. Guides (for when each step arrives)

**A. Add keys to GitHub (step E3)**
1. Open https://github.com/rrraiyan/youtube-autopilot while signed in.
2. Click **Settings** (top bar of the repository).
3. In the left menu click **Secrets and variables**, then **Actions**.
4. Click **New repository secret**.
5. Name: `GEMINI_API_KEY`; Secret: paste your key; click **Add secret**.
6. Repeat for `PIXABAY_API_KEY`.

**B. Create the Cloudflare account (step E4)**
1. Open https://dash.cloudflare.com/sign-up.
2. Sign up with your email and a new password (Claude never sees it).
3. Confirm the email Cloudflare sends you.
4. Tell Claude "Cloudflare is ready". If any page asks for a card, stop and tell Claude first.

**C. YouTube channel and key (step E6)** — a step-by-step guide will be written when E6 starts, since it depends on the niche chosen.

## 9. Decided later the same day (17 November 2026)

1. **Comment replies:** planned for **later**. The AI drafts replies and the owner approves each one before it is posted. Not in the first version. Posting replies needs the owner's YouTube sign-in (OAuth), not just a key.
2. **Alerts:** shown on the **dashboard**, plus **GitHub's built-in emails** when a cloud job fails. No separate email sending, so $0.
3. **The friend:** the owner tells the friend before the first push.

## Sources (official pages, read 17 November 2026)

- R2 pricing: https://developers.cloudflare.com/r2/pricing/ ; R2 setup: https://developers.cloudflare.com/r2/get-started/
- D1 pricing: https://developers.cloudflare.com/d1/platform/pricing/
- Workers pricing: https://developers.cloudflare.com/workers/platform/pricing/
- Zero Trust plans: https://www.cloudflare.com/plans/zero-trust-services/
- GitHub Actions billing: https://docs.github.com/en/billing/managing-billing-for-your-products/managing-billing-for-github-actions/about-billing-for-github-actions
- GitHub secrets: https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions
- YouTube quota costs: https://developers.google.com/youtube/v3/determine_quota_cost
