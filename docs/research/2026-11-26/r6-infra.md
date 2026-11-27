# R6: GitHub infrastructure limits (researched 2026-11-26)

## Access caveat
Direct fetches of docs.github.com failed in this session (DNS: getaddrinfo ENOTFOUND docs.github.com). docs.github.com must be added to the session's allowed network domains before any page can be read directly. Every fact below therefore comes from WebSearch result snippets that link to official docs.github.com or github.blog URLs. None was read in full, so all are marked REPORTED. Re-verify against the linked pages.

## 1. Free plan, private repos
- Actions minutes: 2,000 per month for GitHub Free. Public repos' standard runner minutes are free. REPORTED. https://docs.github.com/en/billing/concepts/product-billing/github-actions
- Linux runner spec, private repo: 2 vCPU / 7 GB RAM / 14 GB SSD. REPORTED from model memory only, not confirmed by any source found. Public-repo spec not confirmed. https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- Job time limit: 6 hours per job (default timeout-minutes 360). REPORTED (search snippet of the limits page). https://docs.github.com/en/actions/reference/actions-limits
- Concurrent jobs, Free plan, standard runners, private repos: 20. REPORTED (search snippet, limits page).

## 2. Artifact storage
- Free plan storage: 500 MB, listed in the billing table. REPORTED. Snippets disagree on whether artifacts, caches and Packages share one pool. One version says pooled with Packages and cache; another says cache is a separate 10 GB allowance. Unresolved. https://docs.github.com/en/billing/concepts/product-billing/github-actions
- Behavior when exceeded (upload fails or is only billed): NOT FOUND.
- Daily-average counting: NOT FOUND.
- Default retention: 90 days. Custom retention via retention-days (upload-artifact). Changing retention affects only new artifacts. REPORTED. https://docs.github.com/en/actions/writing-workflows/choosing-what-your-workflow-does/storing-and-sharing-data-from-a-workflow
- Changelog: from 2026-10-01, checks, workflow runs and statuses fall under the same retention setting. REPORTED. https://github.blog/changelog/2026-08-27-actions-retention-will-cover-checks-workflow-runs-and-statuses

## 3. Releases
- Max asset size: under 2 GiB per file. Max 1,000 assets per release. No total release size limit. REPORTED. Community reports of HTTP 422 above 1,000 assets are anecdotal. https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases
- Whether private-repo release assets count against a quota: NOT FOUND (docs say no total size limit).
- Release assets downloadable in the GitHub mobile app: NOT FOUND.

## 4. actions/cache
- Size: 10 GB per repo by default. Repos may exceed it on pay-as-you-go at $0.07/GiB-month (Nov 2025 changelog). Free accounts get 10 GB. REPORTED. https://github.blog/changelog/2025-11-20-github-actions-cache-size-can-now-exceed-10-gb-per-repository/
- Eviction: entries not accessed in over 7 days are removed. Oldest entries are evicted when over the size cap. REPORTED. https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching
- Saving with an existing key: the cache is immutable. The existing entry is not changed; a new key is needed. REPORTED (official docs stated this, per search summary).
- Recommended pattern for a per-run cache: key with run_id and run_attempt, with restore-keys set to a stable prefix. Restore picks the most recently created match. REPORTED from a third-party blog only (oneuptime.com, Sept 2026). No official endorsement found.

## 5. Scheduled workflows and 60-day inactivity
- Documented rule: in a public repo, scheduled workflows are disabled after 60 days without repository activity. The docs statement covers public repos. Private repos: no official source found saying the rule applies. Unofficial reports say schedules may not fire on free private repos without recent activity. REPORTED. https://docs.github.com/en/actions/writing-workflows/choosing-when-your-workflow-runs/events-that-trigger-workflows

## 6. GitHub mobile app
- Run workflow_dispatch from the mobile app: YES. Workflow view, Repository > Actions > Workflows. REPORTED. https://github.blog/changelog/2024-07-30-run-workflows-set-as-workflow_dispatch-manually
- Enter inputs on mobile: NOT CONFIRMED. Web and CLI support inputs (up to 25). https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow
- Comment on issues: NOT SEARCHED. Expected to be yes; unverified.
- Push notifications for failed runs: YES. Settings > Configure notifications, with an option for failed runs only. REPORTED. https://github.blog/changelog/2023-01-17-push-notifications-for-actions-on-mobile

## 7. GitHub Models
- `permissions: models: read` exists. Required for GITHUB_TOKEN access to the Models API in Actions. REPORTED. https://github.blog/changelog/2025-05-15-modelsread-now-required-for-github-models-access
- Free usage: rate-limited, no-cost tier, per model; exact limits not found. REPORTED. https://docs.github.com/en/billing/concepts/product-billing/github-models

## Implications for the repo (not changed)
- ~250 MB per run against a 500 MB free artifact/Packages allowance is tight, especially with several runs in a 3-day window. Consider releases (up to 2 GiB per file) or deleting artifacts after upload.
- A cache keyed with a fixed key cannot update; use run_id-based keys as above.
