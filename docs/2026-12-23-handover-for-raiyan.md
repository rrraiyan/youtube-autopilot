# Handover for Raiyan: dashboard and shows (23 December 2026)

Everything Prangon's side has built is now on GitHub in two branches. Nothing is merged, and `main` is untouched.

| Branch | What it holds | Built on | Merging into `main` (e9466e7) |
|---|---|---|---|
| `feat/dashboard-password` | The dashboard (`dashboard/`) | your `cd2c336` | No conflicts |
| `feat/sitcom-director` | The shows engine that runs on the PC (`src/autopilot/sitcom`, `src/autopilot/shows`, `youtube.py`) | `feat/bangla-comedy` | Conflicts in `.env.example`, `src/autopilot/voice.py`, `tests/conftest.py` |

Ask Prangon privately for the dashboard address, an invite link and the engine token. This repository is public, so please keep them out of it.

## What the dashboard does now
- **Today:** to approve, stuck, running, posting today, free allowance left.
- **Projects:** each show has its own look, language, YouTube channel and posting slots. Your explainers are a project too, linking to your pages.
- **Episodes:** status, comments, Approve, Reject, Continue, Start over, and 3 to 5 Shorts per episode to watch and approve.
- **Calendar:** approving a video gives it the next free slot. `/results` shows views and watch time.
- **Team:** invite links.

Your pages, actions and tests are kept, and your tables are unchanged. All 112 dashboard tests pass.

## Run it
- Dashboard, from `dashboard/`: `npm install`, `npx wrangler d1 migrations apply autopilot --local`, then `npx wrangler dev`. Tests: `npx vitest run`.
- PC watcher: `python -m autopilot.sitcom.dashboard watch`. It needs `DASHBOARD_URL` and `DASHBOARD_ENGINE_TOKEN` in `.env`. Only one PC should run it against the live dashboard, or work could be started twice.
- Claude sign-in: `docs/claude-sign-in.md`. YouTube: `docs/youtube-setup.md`.
- The live site is deployed from Prangon's Cloudflare account, so a merge doesn't change it. Prangon has to deploy.

## Yours to pick up
1. **Merge order:** the dashboard first (clean), then the shows engine (three conflicts). In `voice.py`, keep your changes plus the `usage.count("voice")` line before each Gemini voice request.
2. **"Make now" for explainers** needs `GITHUB_TOKEN` and `GITHUB_REPO` set on the dashboard. Until then a topic waits in the queue.
3. **Explainer videos can't be played on the dashboard** until the `S3_*` storage settings are set on the dashboard itself. GitHub has them since the evening of 23 December, and a test upload worked.
4. **Explainer posting:** the calendar only posts show episodes and Shorts. Explainers still use your upload-by-hand page.

## Not finished
- YouTube upload and results are tested against a stand-in only. No channel is connected yet.
- Episode 1 and its four Shorts are waiting for Prangon's approval.
- Where the PC's work should run in future is undecided. Prangon doesn't want to add a payment card.
- Ideas kept for later: make two pictures and keep the better one; mouths that match the words. See `docs/2026-12-23-engine-comparison.md`.

Shows engine tests on Prangon's Windows PC: 515 passed, 2 skipped. They haven't been run with your latest `main` merged in.
