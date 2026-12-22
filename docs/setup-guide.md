# Setup guide: put the engine online for $0

This guide takes you from nothing to a working dashboard and scheduled jobs. Do the parts in order. Every step that nobody has tried yet is marked **(not tried yet)**. If a step fails, stop and tell Raiyan or Claude what the screen said.

Words used here:
- **Worker**: a small program that Cloudflare runs for you. It is the dashboard.
- **D1**: Cloudflare's free database. It holds topics, videos and comments.
- **Bucket**: online storage for the video files. R2 and Backblaze B2 are two places that offer one.
- **Secret**: a password or key. Never paste one into a chat, a file in the repository, or a screenshot.
- **GitHub Actions**: GitHub's free machines that run the engine jobs.

You need: a computer with Node.js (npm) and [uv](https://docs.astral.sh/uv/) installed, and the repository open in a terminal.

## Part 1. Storage for video files

1. Create a free Cloudflare account at cloudflare.com. (not tried yet)
2. In the Cloudflare dashboard open R2 and try to create a bucket named `autopilot-videos`. (not tried yet)
   - Reports from other people say R2 may ask for a payment card before your first bucket. This is not verified.
   - If it asks for a card and you do not want to give one, use step 3 instead.
3. Fallback: create a free Backblaze B2 account and a private bucket. B2 is S3-compatible (it speaks the same language as R2) and reportedly gives 10 GB free. Not verified. (not tried yet)
4. Write down these five values. They are called the S3 settings, for either provider:
   - `S3_ENDPOINT`: for R2 `https://<account_id>.r2.cloudflarestorage.com` (your account id is shown on the R2 page). For B2, the endpoint shown on the bucket page.
   - `S3_BUCKET`: the bucket name.
   - `S3_REGION`: for R2 the word `auto`. For B2 the region name shown for your bucket.
   - `S3_ACCESS_KEY_ID` and `S3_SECRET_ACCESS_KEY`: create an access key limited to this bucket (R2: "Manage API tokens", Object Read and Write; B2: "Application Keys"). The secret is shown only once; save it somewhere private. (not tried yet)

## Part 2. The dashboard (Worker and database)

All commands run in the `dashboard` folder: `cd dashboard`, then `npm install` once.

1. Log in: `npx wrangler login`. A browser window opens; approve it. (not tried yet)
2. Create the database: `npx wrangler d1 create autopilot`. It prints a `database_id`. Paste it into `dashboard/wrangler.toml` in place of the all-zeros id. (not tried yet)
3. Create the tables: `npx wrangler d1 migrations apply autopilot --remote`. (not tried yet)
4. Deploy: `npx wrangler deploy`. It prints the dashboard address, like `https://autopilot-dashboard.<name>.workers.dev`. Write it down; it is your `DASHBOARD_URL`. (not tried yet)
5. Make up a long random password for the engine (at least 32 characters; a password manager can generate one). This is `ENGINE_TOKEN`.
6. Set the Worker secrets. For each name run `npx wrangler secret put NAME` and paste the value when asked. (not tried yet)

   | Name | Value |
   | --- | --- |
   | `ENGINE_TOKEN` | the password from step 5 |
   | `OWNER_EMAIL` | the email you will log in with |
   | `ACCESS_TEAM_DOMAIN` | from Part 3 |
   | `ACCESS_AUD` | from Part 3 |
   | `GITHUB_TOKEN` | from Part 4 |
   | `GITHUB_REPO` | `owner/repository`, as in the repository's web address |
   | `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | from Part 1 |

   You can set `ENGINE_TOKEN`, `OWNER_EMAIL`, `GITHUB_REPO` and the S3 ones now and the rest after Parts 3 and 4.

## Part 3. Cloudflare Access (the login in front of the dashboard)

Access asks for your email and sends a one-time code. The free plan covers up to 50 users.

1. In the Cloudflare dashboard open Zero Trust (it asks you to pick a team name and the free plan; this may ask for a card, not verified). (not tried yet)
2. Open Access, then Applications, then Add an application, type "Self-hosted". Set the domain to your dashboard hostname (the part of `DASHBOARD_URL` after `https://`). Add a policy with action Allow and rule "Emails" set to your email only. Login method: one-time PIN. (not tried yet)
3. Open the application and copy its "Application Audience (AUD) tag". That is `ACCESS_AUD`. Your team domain is `<team-name>.cloudflareaccess.com`. That is `ACCESS_TEAM_DOMAIN`. Set both as Worker secrets (Part 2, step 6). (not tried yet)
4. Add a second application for `<hostname>/api/*` (same hostname, path `/api/*`) with a policy of action **Bypass** for Everyone. Without this, Access blocks the engine's calls before they reach the Worker, because the engine cannot type a one-time code. The Worker still checks `ENGINE_TOKEN` itself. (not tried yet; not tested that this is enough)
5. Open the dashboard address in your browser. You should get the email-code login, then the dashboard. (not tried yet)

## Part 4. GitHub secrets and the "Make now" token

1. Make a fine-grained GitHub token: GitHub, Settings, Developer settings, Personal access tokens, Fine-grained tokens, Generate. Pick only this repository. Permission: Actions, Read and write. Set an expiry (it will stop working then; make a new one). Save the token as the Worker secret `GITHUB_TOKEN`. (not tried yet)
2. In the repository open Settings, Secrets and variables, Actions, and add each of these as a repository secret:

   | Secret | Used by | Where it comes from |
   | --- | --- | --- |
   | `DASHBOARD_URL` | both workflows | Part 2, step 4 |
   | `ENGINE_TOKEN` | both | Part 2, step 5 |
   | `GEMINI_API_KEY` | both | Google AI Studio |
   | `PIXABAY_API_KEY` | make | stock clips (optional). There is no Pexels key: Pexels no longer issues them, so Pexels is off. |
   | `S3_ENDPOINT`, `S3_BUCKET`, `S3_REGION`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | make | Part 1 |
   | `YOUTUBE_API_KEY` | daily | Part 5 |
   | `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN` | daily | Part 5 |
   | `WIKIMEDIA_CONTACT` | daily | optional: an email or web address Wikipedia can reach you at if the engine misbehaves |

## Part 5. YouTube (comments)

1. In Google Cloud Console create a project and enable "YouTube Data API v3". (not tried yet)
2. Create an API key (Credentials, Create credentials, API key). This is `YOUTUBE_API_KEY`; it only reads comments. (not tried yet)
3. Open the OAuth consent screen and fill in the basic details. Set the publishing status to **In production**. If you leave it on "Testing", the sign-in expires after 7 days and comment replies stop. Whether an unverified production app keeps its sign-in is not verified. (not tried yet)
4. Create an OAuth client of type **Desktop app**. Copy the client id and secret (`YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`). (not tried yet)
5. On your computer, with those two values set as environment variables, run `uv run python -m autopilot.engine auth`. It opens a Google sign-in; log in with the channel's account and allow it. It prints a refresh token. Save it as the GitHub secret `YOUTUBE_REFRESH_TOKEN`. The `auth` command has not been tested against Google. (not tried yet)

## Part 6. Turning on the schedules

The two workflows are `engine-daily.yml` (every day 06:00 UTC: trends, comments, and learning on Sundays) and `engine-make.yml` (Mondays 06:00 UTC: one video). Scheduled runs and the dashboard's "Make now" button only work once these files are on the `main` branch. Merging to `main` needs the owner's go-ahead; nobody will do it without it.

1. After the merge, open the repository's Actions tab, choose "Engine daily", then "Run workflow". Check the run turns green and the dashboard shows the run. (not tried yet)
2. Approve a topic on the dashboard, press "Make now", and check the "Engine make video" run starts. (not tried yet)

## If something fails

- The run log names a missing variable: add that secret (Part 4).
- The engine gets a login page or a 403 instead of data: the Bypass application in Part 3, step 4 is missing or wrong.
- Everything in the Worker answers 401 or 403 in your browser: check `ACCESS_TEAM_DOMAIN`, `ACCESS_AUD` and `OWNER_EMAIL`.
