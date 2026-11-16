# YouTube Autopilot: design and action plan

Date: 2026-11-16. Status: draft, waiting for owner approval. Nothing is built yet.

Facts marked **(verified)** were checked online on 2026-11-16. Facts marked **(reported)** come from third-party articles only. Facts marked **(not verified)** are from memory and must be checked in the phase that depends on them.

## 1. What this is and why

A side project with an income target. One person owns it and wants it to run with as little of their time and money as possible.

The system watches what is trending inside one chosen niche, makes videos on those topics, gets them onto one YouTube channel, replies to comments, learns from the owner's decisions and from how each video performs, and shows a dashboard that says what is happening and what needs the owner.

## 2. Goals, non-goals, anti-goals

**Goals**
- Reach YouTube monetization, then earn. Entry is 1,000 subscribers plus 4,000 long-form watch hours in 12 months, or 10 million Shorts views in 90 days (reported). One article says this rises to 8,000 hours and 20 million views on 2027-02-01 (reported, unconfirmed).
- Running cost of $0 a month. Paid items only where they clearly raise results, each one optional and switchable.
- Owner approves every video at first. Later the owner can switch approval off.
- Keeps running when the owner's PC is off. Dashboard usable from a phone.
- Production grade: scheduled, logged, tested, recoverable after a failed run, secrets kept out of the code.

**Non-goals (for now)**
- Instagram, TikTok or any second platform.
- AI-generated video footage or avatars. Cloning anyone's voice other than the owner's.
- More than one channel.
- Languages other than English.

**Anti-goals (these make it a failure even if it runs)**
- A channel YouTube classes as "inauthentic": template-based, near-identical, mass-produced videos. YouTube tightened this in July 2026 and judges the whole channel, not single videos (reported).
- Anything that breaks platform terms: scraping, fake engagement, spam replies, reused copyrighted footage or music.
- Publishing unchecked factual claims.
- Silent failure: a broken run that nobody notices.

## 3. Constraints that shape the design

| Constraint | Status | Effect on the design |
| --- | --- | --- |
| Videos uploaded through a new, unaudited Google API project are locked to private and cannot be appealed | verified, Google API docs | Until the audit passes, the owner uploads by hand in YouTube Studio. The system prepares everything else. |
| The audit is free but approval and timing are uncertain | not verified | Apply early. The design must work forever in hand-upload mode if the audit never passes. |
| Free Gemini tier is small: about 20 requests a day on main models, about 500 on light models | reported; Google no longer publishes numbers | Count AI calls per video. Keep the AI provider swappable. Add a second free provider as fallback. |
| GitHub scheduled jobs: 2,000 free minutes a month in a private repository, unlimited in a public one | reported | Start private. Measure minutes per video in Phase 2. Go public only if needed. A public repository's schedule is switched off after 60 days without repository activity (reviewer checked GitHub's docs), which the overdue-job timer catches. |
| Shorts pay roughly 3 to 14 percent of what long-form pays per view | reported | Long-form is the product. Shorts are cut from it to bring viewers in. |
| A Google sign-in for an app left in "testing" mode expires every 7 days | not verified | Set the app to "in production" before relying on stored sign-in. Check in Phase 0. |
| Owner is in Bangladesh | Monetization program: available (Google's help page lists Bangladesh). Gemini: listed as supported on Google's regions page in two languages, free tier by country not stated. Payout currency and method: not verified | Confirm Gemini free access and AdSense payout in Phase 0. Write for a US and UK audience, where ad rates are higher (not verified). |
| Owner has little time each week and no fixed income target | owner, 2026-11-16 | Start at one long video a week plus its Shorts. Approval must take under ten minutes on a phone. Raise the pace only when approval is switched off or the owner asks. |
| Stock clips: Pexels allows commercial use, 200 requests an hour, 20,000 a month | reported | Enough. Cache clips. Avoid recognizable people where possible. |

### Fact-check results (2026-11-16, official pages)

- **Confirmed:** a Google sign-in for an app in "testing" mode expires after 7 days. Whether "in production" removes this for upload access is not stated; test it in Phase 0.
- **Confirmed:** the audit is requested through YouTube's "API Services Audit and Quota Extension" form, which asks for a working upload demo or screen recording. Fee, review time and whether a one-person tool passes are not stated.
- **Confirmed:** Gemini's search-backed lookup is not available on the free tier. Research therefore starts with Wikipedia and links the owner supplies.
- **Confirmed:** AdSense pays Bangladesh by cheque or wire transfer, monthly. Currency and threshold are not stated on the pages read.
- **Still unknown (visible only inside the owner's accounts):** current Gemini free daily limits, whether Cloudflare R2 needs a payment card and bills overage.

## 4. Approaches considered

| | A: free cloud (chosen) | B: owner's PC | C: Claude desktop tasks as the brain |
| --- | --- | --- | --- |
| Runs on | GitHub scheduled jobs plus a free web host | A program and dashboard on the PC | Scheduled Claude tasks |
| Cost | $0 | $0 | $0 extra, uses the Claude plan |
| For | Runs with the PC off, phone dashboard | Most rendering power | Best scripts |
| Against | Bound by free-tier limits | PC must stay on, no phone access | PC must stay on, hardest to make dependable |

The owner picked A on 2026-11-16 because it is the only one that runs unattended.

## 5. How it works

```
 Trend watch ─▶ Topic queue ─▶ Script + sources ─▶ Quality checks ─▶ Voice ─▶ Video + Shorts ─▶ Package
      ▲                                                                                        │
      │                                                                                        ▼
 Channel stats ◀── YouTube ◀── Publish (hand upload now, automatic after audit) ◀── Owner approval
      │                │
      ▼                ▼
 Learning notes ◀── Comments ─▶ Reply drafts ─▶ Owner approval (later automatic for safe ones)
```

Everything writes its status to one database. The dashboard reads that database.

### Parts

1. **Trend watch.** Runs daily. Collects candidate topics inside the niche from free, official sources only (YouTube's own API, public feeds, the channel's own stats). Scores each by interest, competition and fit with the niche angle. Which sources to use is left to the builder, within the terms-of-service rule.
2. **Topic queue.** Ranked list on the dashboard. The owner can add, remove or pin topics.
3. **Script writer.** First fetches real pages on the topic (search-backed AI lookup or direct page fetches from chosen sites) and stores their text. Then writes a 6 to 10 minute script with a source for every factual claim, plus title, description, tags, thumbnail text and two or three Shorts cut points. Each script must carry the channel's own angle, not a summary of other videos.
4. **Quality checks.** Automatic, before the owner sees anything: every claim is backed by a quoted passage from the stored page text, so an invented source cannot pass; the script is not too similar to earlier ones; no policy problems (medical, financial or legal advice, copyright, misleading title); audio and video files are technically sound. Failures go to "Needs attention" with the reason.
5. **Voice.** Kokoro, an open-source voice model that runs on the free job machine and allows commercial use (reported, Apache 2.0 license). This is the default (owner's decision, 2026-11-16). **Owner's-voice option:** a setting that narrates in a copy of the owner's voice, made from one short recording the owner supplies once. Candidate engine: Chatterbox, open source and free for commercial use, copies a voice from a few seconds of audio (reported; speed on the free job machine is disputed and must be measured). Tested in Phase 2 after the default voice works; kept only if it runs within the free minutes and sounds right to the owner. The recording is stored as a secret, never in the code.
6. **Video maker.** FFmpeg, a free video tool. Stock clips matched to each script section, captions, simple charts and text cards made by the system, background music from a licence-safe source. One long video and its Shorts per topic.
7. **Approval.** Dashboard shows the video, script, sources and check results. Owner chooses approve, edit or reject and can leave a note. Every decision is saved. An edit can change the title, description or script text. A script edit re-runs voice and video for that item and returns it to the queue. "Approved without edits" means no script change (my call).
8. **Publish.** Before the audit: the dashboard offers the files and copy-ready title and description, the owner uploads in YouTube Studio or the YouTube phone app and pastes the video link back. Expect a few minutes per video, since the file is a few hundred MB (my call: either device; files are exported at 1080p at a modest size). After the audit: automatic upload at a scheduled time. The AI-content disclosure is set honestly either way.
9. **Comments.** Checked a few times a day. Each comment is sorted: simple thanks or praise, a question the video answers, a question it does not answer, criticism, spam or abuse. The system drafts replies for the first two. The rest go to the owner or are ignored. A daily reply cap prevents spam-like behaviour.
10. **Learning.** Not AI retraining. The system keeps a written "channel playbook" that it rebuilds weekly from the owner's approvals, edits and rejections, from each video's views and how long people watch, from thumbnail click rate when it arrives (this comes only through YouTube's bulk reporting service, with a delay of days, and only for dates after the report is switched on; reviewer checked this against Google's docs), and from comment themes. The playbook is fed into every later script and topic score. The owner can read and edit it.
11. **Dashboard.** Phone-friendly, behind a login. Sections: Needs attention, Approval queue, Pipeline status, Channel numbers, Comments, Free-tier usage, Playbook, Settings.
12. **Alerts.** A daily email summary and an immediate email when something needs the owner: a failed run, a free-tier limit close, a policy warning or strike, a video waiting more than 24 hours. A separate timer on the web host checks that every scheduled job has reported in on time and emails when one is overdue, because a job that never starts cannot report its own failure.

### Where each part lives (builder's starting point, my call)

| Need | Choice | Free allowance |
| --- | --- | --- |
| Scheduled work and rendering | GitHub Actions, Python | 2,000 min/month private (reported) |
| Dashboard and its small server | Cloudflare Pages and Workers | 100,000 requests/day or more (reported, sources differ) |
| Database | Cloudflare D1 | about 5 GB, daily row limits enforced since 2026-09-01 (reported) |
| Video and audio files | Cloudflare R2 | 10 GB (reported, consistent). Holds only finished videos awaiting approval or upload; each is deleted once its upload is confirmed. Stock clips are not stored here: the system keeps clip IDs and re-downloads at 1080p. Check in Phase 0 whether R2 needs a payment card and bills overage (not verified); if so, set a hard usage alert |
| Dashboard login | Cloudflare Access | free up to 50 users (reported) |
| AI writing | Gemini free tier, second free provider as fallback | see section 3 |
| Stock clips | Pexels, Pixabay as second source | see section 3 |

The AI provider, voice engine and clip source each sit behind a small interface so one can be swapped without touching the rest.

### Switching the owner out of the loop

Approval can be switched off per area, in Settings, once its condition is met:
- **Videos:** the audit has passed and the last 20 videos were approved without edits. After that, a video publishes on its own only if every quality check passes. Any failure still waits for the owner.
- **Comment replies:** the last 50 drafted replies in a category were approved without edits.

The owner can switch approval back on at any time. A policy warning from YouTube switches it back on automatically.

## 6. Money

**Running cost: $0** if the free tiers hold.

**Paid options, in order of value. None is needed to start.**
1. A paid AI model for scripts only. Script quality drives views and the monetization review. Estimated at a few dollars a month at this volume (not priced). Add it if free-tier scripts need heavy edits after the first 10 videos.
2. A custom domain for the dashboard, about $10 a year. Convenience only.

**Income before monetization:** affiliate links in descriptions need no threshold. Add them once the niche is chosen and only where they fit the video.

**Honest expectation:** most new channels never reach monetization, and it usually takes months. This plan raises the odds through niche choice and quality. It cannot promise income.

## 7. Risks

| Risk | What we do |
| --- | --- |
| Channel judged inauthentic | Low volume, sourced scripts, own angle, varied structure, owner review, similarity check |
| Audit refused or slow | Hand-upload mode is fully supported and costs about a minute per video |
| A free tier shrinks or ends | Swappable providers, usage shown on the dashboard, alert at 80 percent |
| Copyright claim on a clip or music | Licence-safe sources only, licence recorded per clip, claims go to Needs attention |
| Wrong facts published | Source per claim, owner review, a correction routine (pinned comment, description edit) |
| Sign-in to YouTube expires | Alert, plus a documented two-minute re-login |
| Free job runs are late or skipped | Every job is safe to re-run and picks up where the last one stopped |

## 8. Action plan

Each phase ends with something the owner can see and check. The next phase starts only after the owner says so.

**Phase 0. Accounts and access (owner, about an hour, guided step by step)**
- Create the YouTube channel, a Google Cloud project, a private GitHub repository and a Cloudflare account. Get the AI and stock-clip keys.
- Verify the three "not verified" items in section 3 against official pages.
- Switch on YouTube's bulk reporting so click-rate data starts collecting.
- Done when: every key is stored as a secret and a test script can read the channel's name through the API.

**Phase 1. Niche choice (one session)**
- Research pass proposing three to five niches. For each: audience size, competition, ad value, how well stock footage can show it, monetization risk, and the specific angle.
- Done when: the owner has picked one niche and angle and it is written into the playbook.

**Phase 2. First video by hand-run (the core)**
- Build parts 3 to 6: script, checks, voice, video, Shorts, package. Run on command.
- Measure job minutes and AI calls per video against the free limits.
- Then test the owner's-voice option on the same script and compare.
- Done when: the owner has watched one full video and its Shorts, judged them worth publishing, and uploaded them by hand. If the quality is not there, stop and rethink before building more.

**Phase 3. Dashboard, approval and memory**
- Build parts 7, 10 and 11 and the hand-upload flow of part 8.
- Done when: a video goes from queue to approved to published, with review and approval done on a phone, and an edit note visibly changes the next script.

**Phase 4. Schedule, trends and stats**
- Build parts 1, 2 and 12. Turn on the schedule: one long video a week plus its Shorts.
- Pull channel stats daily and feed them into topic scores.
- Done when: the system runs for two weeks without anyone starting it, and each problem in that time showed up as an alert.

**Phase 5. Comments**
- Build part 9 in approval mode.
- Done when: replies drafted, approved on the dashboard and posted for one week with no spam flags.

**Phase 6. Audit and automatic publishing**
- Apply for the Google audit as soon as Phase 3 gives a working product to show.
- When it passes, switch on automatic upload, still behind owner approval.
- Done when: an approved video publishes on schedule with no hand upload.

**Phase 7. Autopilot and income**
- Switch approval off area by area as the conditions in section 5 are met.
- Add affiliate links. Apply for monetization when the thresholds are reached.
- Monthly review on the dashboard: what earned, what did not, what the playbook changed.

**Build quality throughout:** tests written before each part, every part reviewed before the next begins, one written runbook for setup and recovery.

## 9. Owner's decisions (2026-11-16)

1. Income: no fixed target. The aim is to get monetized and earn as much as the channel can.
2. Time: little. The plan starts at one long video a week.
3. Voice: AI voice by default. The owner will supply one recording so the system can offer narration in their voice as an option. No regular recording.
4. Country: Bangladesh.

**Accepted risk:** the reviewer flagged that stock clips plus AI voice plus AI scripts is the pattern YouTube's monetization review targets. With an AI voice, the channel's own angle, sourced research, system-made charts and the owner's edits carry the whole case for originality. Phase 2's quality gate is where this gets judged.

## 10. Left to the builder

Database layout, file layout, exact trend sources (within the rules above), scoring formulas, caption method, thumbnail method, music source, prompt wording, test framework, email service.

## Sources

- https://developers.google.com/youtube/v3/docs/videos/insert
- https://thedesk.net/2026/07/youtube-clamps-down-low-quality-ai-slop/
- https://metricool.com/youtube-ai-content-rules-monetization/
- https://www.technobezz.com/news/google-slashes-free-gemini-api-requests-to-20-per-day-2025-12-20-gl06
- https://www.scriptbyai.com/gemini-api-free-tier-limits/
- https://cicdcalculator.com/github-actions-free-tier
- https://vidiq.com/blog/post/youtube-shorts-monetization/
- https://air.io/en/monetization/youtube-partner-program-requirements-2026-the-complete-guide
- https://air.io/en/trending/youtube-updates-its-monetization-rules-what-creators-need-to-know
- https://developers.cloudflare.com/changelog/post/2026-09-01-d1-free-tier-limit-enforcement/
- https://freetier.co/cloudflare-free-tier
- https://www.promptquorum.com/power-local-llm/piper-vs-kokoro-tts
- https://help.pexels.com/hc/en-us/articles/900005851863-Do-I-have-to-pay-for-higher-limits
