# R9 findings: YouTube Data API upload, OAuth, and status flags (as of 2026-11-26)

## Access caveat
- developers.google.com could not be fetched from this session. curl returned exit 56 (proxy), and WebFetch returned ENOTFOUND for developers.google.com. Every Google-side fact below comes from WebSearch snippets, so none is VERIFIED by reading the page.
- Status labels: REPORTED = seen in search results or third-party sources, not read on the official page. UNCONFIRMED = not found in any source reached.

## 1. Revision history and quota
- **2026-11-02 "unverified uploads no longer private" entry: UNCONFIRMED.** Google's revision history page was not reachable. One third-party source (cited in the search results, title "TL;DR" blog, date not verifiable) says the 2020 private-only rule was reversed on 2 Nov 2026. No official source confirmed it. Page to check: https://developers.google.com/youtube/data/revision_history
- **Conflicting official-looking text:** the videos.insert reference and the videos resource overview (https://developers.google.com/youtube/data/reference/rest/v3/videos/insert and https://developers.google.com/youtube/v3/docs/videos) still say uploads from unverified projects created after 28 July 2020 are restricted to private viewing until audited. Search snippets did not show whether that text was changed after 2 Nov 2026.
- **videos.insert quota cost: conflicting.** Older quota-calculator copies list 1600 units. Other copies list 100. Third-party sources say the cost was cut to 100 on 4 Dec 2025 and that video uploads moved to their own bucket (100 calls/day, 1 unit each) on 1 Jun 2026. Calculator: https://developers.google.com/youtube/v3/determine_quota_cost
- **Default daily quota: 10,000 units** per project, reset at midnight Pacific. Source: quota docs surfaced by search (https://developers.google.com/youtube/data/determine_quota_cost). Raising it requires a compliance audit: https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits
- **"Quota math changed" posts:** REPORTED only, via third-party blogs. A GitHub issue (https://identichosting.duckdns.org/googleapis/google-api-python-client/issues/2753) reports 429 upload errors from late May 2026. Treat it as anecdotal.

## 2. OAuth refresh tokens and youtube.upload
- **7-day expiry for Testing apps: REPORTED.** Google Ads API forum posts say refresh tokens issued while the publishing status is Testing expire after 7 days, which shows as invalid_grant. Examples: https://groups.google.com/g/adwords-api/c/WDgwEZT6Cd0 and https://discuss.google.dev/t/oauth2-refresh-token-expiration-and-youtube-api-v3/160874
- **Production status: REPORTED.** Google's production-readiness overview (https://developers.google.com/identity/protocols/oauth2/production-readiness/overview) says In production lifts the 100-test-user cap and the 7-day limit for Testing apps. Forum replies say tokens must be regenerated after the switch, and one user reported expiry continued. Google also lists other causes of expiry (password change, revoked access).
- **Unverified app in production, 100-user cap: UNCONFIRMED.** No source reached states this. It is my background understanding that unverified apps are limited to about 100 users, but that is not verified here.
- **Long-term validity for the owner's own account:** UNCONFIRMED. Refresh tokens may stay valid once the app is In production, but the forum evidence is mixed.
- **youtube.upload sensitive or restricted: UNCONFIRMED.** The sensitive-scope page (https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) and the restricted-scope page (https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification) were surfaced but not read. The authoritative scope list is in the OAuth API verification FAQ. Deleting videos is cited as a sensitive-scope example, so youtube.upload is probably sensitive, but that is inference.

## 3. thumbnails.set and captions.insert
- **thumbnails.set channel requirement: REPORTED.** A third-party vendor (Ayrshare, https://www.ayrshare.com/docs/help-center/technical-support/youtube_thumbnail_unverified_channel) says custom thumbnails need phone-verified channels and that a 403 usually means the channel is unverified. Google's own thumbnails.set reference (https://developers.google.com/youtube/data/reference/rest/v3/thumbnails/set) confirms a 403 when the user lacks permission to set custom thumbnails. It does not name phone verification in the snippets reviewed. Set only after processingStatus is succeeded.
- **captions.insert quota: REPORTED** at 400 units per call (quota table snippet; reference https://developers.google.com/youtube/data/reference/rest/v3/captions/insert).
- **captions.insert channel or scope requirement: UNCONFIRMED.** Nothing found on the OAuth scope (likely youtube.force-ssl, unverified) or on channel verification.

## 4. status.containsSyntheticMedia and madeForKids
- **containsSyntheticMedia: REPORTED as settable on insert.** The videos resource and the videos.insert reference list status.containsSyntheticMedia as a boolean, alongside selfDeclaredMadeForKids and publishAt (https://developers.google.com/youtube/data/reference/rest/v3/videos/insert). Search results did not describe its effect on viewers.
- **madeForKids:** the resource shows madeForKids as a readable boolean. Snippets say the writable field on insert is status.selfDeclaredMadeForKids. This is from snippets and memory, so confirm on the insert reference.
- Sources: https://developers.google.com/youtube/data/reference/rest/v3/videos

## Recommended checks before building
1. Read the revision history and videos.insert reference directly from an allowed network or browser (developers.google.com needs to be allowed for this session).
2. Confirm the publishing status and user cap in the Google Cloud console OAuth consent screen.
3. Test a private upload and a thumbnails.set call from the actual owner account before relying on either.
