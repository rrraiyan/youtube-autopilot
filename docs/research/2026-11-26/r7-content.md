# R7: Content strategy, packaging, growth (as of 2026-11-26)

Evidence note: WebSearch only. Direct page reads (curl) were blocked by the proxy (HTTP 000), so I could not read YouTube help pages or the YPP announcement first-hand. Search tool summaries of YouTube help pages are marked VERIFIED-via-search (the summary quoted the official page); everything from tracker/creator blogs is REPORTED. Third-party RPM, retention and Shorts figures are weak evidence; treat as planning ranges only.

## 1. Competitive landscape

| Channel | Style | Scale | Source |
|---|---|---|---|
| Wendover Productions | Narrated explainers, stock/B-roll + graphics, 10-25 min, logistics/infrastructure | ~4.9M subs (REPORTED, tracker) ; ~806M total views (REPORTED, date unclear) | https://open.subsub.io/channels/wendoverproductions/view ; https://similarchannels.com/c/wendover-productions |
| Casual Navigation | Maritime "edutainment", ship/sea questions, faceless narrated | 634K subs, 170.7M views, 833 videos, avg ~95K views/video (REPORTED, vidIQ Nov 1 2026 / Playboard). Top video "Why are ships painted red below the waterline?" 12M views. Acquired by Reality Marble (company took it over at 593K subs) | https://vidiq.com/youtube-stats/channel/@casualnavigation/ ; https://playboard.co/en/channel/UC5_HIscbiDZM0dMX-nCksuA ; https://realitymarble.io/reality-marble-acquires-casual-navigation-and-modern-martial-artist/ |
| Real Engineering | Engineering explainers, high production, animation | ~5M subs, ~695M views (REPORTED) | https://similarchannels.com/c/real-engineering |
| Refresh Maritime | Small maritime channel, recent videos low thousands to ~19K views (REPORTED) | n/a | https://playboard.co/en/channel/UCaHOGB9VGllU8wlu2bF4RGA |
| What's Going On With Shipping | Not surfaced by search; I could not verify numbers. Positioned as news/analysis (my knowledge, UNVERIFIED) | - | - |

Wendover shipping data points (REPORTED, aggregator snapshots): "How Ocean Shipping Works (And Why It's Broken)" 19:17, ~4.7M views (2021); "How Overnight Shipping Works" 11:54, 14.1M views (2018). https://rosetta.to/u/wendoverproductions/how-ocean-shipping-works-and-why-it-s-broken

Takeaways:
- Evidence that the niche has demand: a faceless-ish maritime channel reached ~634K subs / ~95K avg views over 833 videos, and a single "why is X like that" video hit 12M. Broad curiosity questions beat industry topics.
- Wendover/Real Engineering are high-production, long, often US-centric and buyer-side. Casual Navigation is ship-centric (hulls, rules of the sea, naval/ship oddities).
- Gap that looks open (my inference, not measured): the producing-end story (Chattogram garments, Alang/Chattogram ship-breaking, jute/tea/rice export chains, South Asian ports, seafarer labour from India/Philippines/Bangladesh) told in a calm explainer format. Big channels rarely do it. Risk: smaller addressable US/UK search demand, and stock footage for these places is thin (see recommendations).
- Room for a low-budget channel: yes in topic space, but the bar is the packaging and retention of channels with big teams; ~95K avg views at 800+ videos is the realistic ceiling for a mature channel, so expect low views for a long time.

## 2. Topic selection with free tools

Quota (VERIFIED-via-search of https://developers.google.com/youtube/v3/determine_quota_cost): default 10,000 units/day; search.list 100 units/call; videos.list, channels.list, playlistItems.list 1 unit/call; every extra page costs again; invalid calls cost >=1. One search result also claimed a separate search.list cap of ~100 calls/day; I could not confirm that, ignore and budget as 100 units each.

Cheap pipeline (avoid search.list for bulk):
1. Maintain a list of ~40-80 seed channels (shipping, logistics, infrastructure, "how X is made", trade/economics explainers). One-time: channels.list (1 unit per 50 ids) -> uploads playlist ID (UC... -> UU...).
2. Weekly: playlistItems.list on each uploads playlist, maxResults=50 (1 unit each, ~80 units), collect last 50 videos per channel.
3. videos.list in batches of 50 ids with part=snippet,statistics,contentDetails (1 unit per batch; 80 channels x 50 = 4,000 videos = 80 units).
4. Total ~200 units/week. Add 10-20 search.list calls (1,000-2,000 units) with queries like "how container shipping works", order=viewCount, publishedAfter=last 12 months, relevanceLanguage=en, regionCode=US, for discovery of new channels. Still far under 10,000/day.

Outlier score (per video):
- views_per_day = views / max(age_days, 7)
- channel_baseline = median views of that channel's last 30 long videos (exclude Shorts via duration >= 180 s... Shorts can be up to 3 min per https://www.argil.ai/blog/how-long-can-youtube-shorts-be, so use duration > 190 s)
- outlier = views / channel_baseline (use age-matched: compare to the median of videos of similar age cohort, or only score videos > 30 days old)
- Keep videos with outlier >= 3, channel subs < 1M (small channels with outliers prove the topic, not the brand). Add a bonus for title pattern (starts with "Why/How") and for South Asia/producer-end fit (keyword match against playbook).
- Output: ranked list of topic + title + outlier + views; the owner (or LLM step) picks one. Must rewrite angle, not copy: playbook says no summarising another channel's video.

Autocomplete: the unofficial endpoint (suggestqueries.google.com/complete/search?client=firefox&ds=yt&q=...) is widely used; unverified here, undocumented and could break. Use for seed expansion ("why are ships", "how do ports", "how does container"). Google Trends: no official API at time of check; use pytrends (unofficial, rate-limited) or manual comparison of 5 terms; low value for evergreen topics. Rank: outlier list first, autocomplete as tie-breaker.

## 3. Packaging

Test & Compare (VERIFIED-via-search of https://support.google.com/youtube/answer/13861714 and https://support.google.com/youtube/answer/16391400): up to 3 thumbnails per video (titles can also be tested per the "A/B test titles & thumbnails" page); winner chosen by watch time share, not CTR; runs until a significant winner or ~2 weeks; desktop Studio setup, Advanced features needed; not for Shorts; thumbnails under 1280x720 get downscaled to 480p in the test. Result labels differ across sources (Winner / Preferred / None / Performed same). Not automatable by public API as far as I could find (UNVERIFIED), so it is a manual 2-minute step.

Chapters (VERIFIED-via-search of https://support.google.com/youtube/answer/9884579): first timestamp 00:00; at least 3 timestamps in ascending order; minimum chapter length 10 s; unavailable with active strikes. Third-party "must cover 100% of video" is unverified. Effect on growth: no solid evidence found; chapters help navigation/search snippets. This is cheap to automate from the script's section list: write "00:00 Intro" then section offsets from the narration timing.

Title/thumbnail practice (REPORTED consensus, not measured here; my judgement): curiosity question + concrete object ("Why are ships painted red below the waterline?" style; the 12M-view Casual Navigation example); <60 characters; one focal object, 3-4 words max on the thumbnail, high contrast; thumbnail and title should add rather than repeat each other. For stock-footage channels the thumbnail is the weak point: no thumbnails are generated now. Free approach: script makes 3 candidate images (best stock still or AI-generated image, crop, large text overlay via Pillow/ImageMagick), owner picks 3 variants to paste into Test & Compare, or just uploads variant A when short on time.

## 4. Length, retention, RPM

- Length (REPORTED, vendor blogs, no YouTube data): 6-12 min typical for faceless explainers; 8-12 recommended to allow mid-roll ads and avoid drop-off beyond ~14 min (https://www.influencers-time.com/youtube-product-explainer-playbook-for-retention-and-rank/ ; https://www.revid.ai/blog/grow-faceless-youtube-channel). Wendover's hits run 12-19 min though with far higher production. The pipeline's 6-8 min is acceptable for early stage; 8-10 min is the sensible target because mid-roll ads need 8+ minutes (YouTube rule, my knowledge, UNVERIFIED here).
- Hook: first 30 s is the critical window; losing >30-40% in the first 30 s signals a weak opening (https://www.vidpal.ai/blog/how-to-improve-retention-on-faceless-videos-2026 , REPORTED). Faceless retention target 40-50% average percentage viewed, >55% strong (REPORTED, same source). Visual change every 5-10 s (https://outlierkit.com/resources/youtube-hooks-and-retention/). The playbook already says open with a concrete scene; add: state the question in the title, answer teaser in the first 15 s, no logo/intro bumper.
- RPM (REPORTED, https://outlierkit.com/blog/youtube-rpm-finance-niche ; https://www.overseeros.com/blog/youtube-rpm-by-niche): finance US $8-15 consensus, UK ~75-90% of US; one dataset for Business & Finance median RPM $2.01 (range $0.73-5.17, <10 channels). Shipping/logistics explainers are closer to "education/business" than "personal finance": plan $3-8 RPM at US/UK-heavy audience, lower if audience skews South Asia. This is my estimate, no source gives a logistics-specific figure. Q4 is 30-50% above average (REPORTED). Shorts RPM ~$0.04-0.21 (REPORTED).
- Monetization-policy risk (REPORTED, unconfirmed against primary): July 2025 "inauthentic content" (formerly repetitious content) policy targets mass-produced, templated content; faceless/AI voice is not banned per se, but templated videos with the same structure and little original insight risk exclusion (https://air.io/en/monetization/youtube-monetization-policy-changes-2026-a-complete-dated-timeline ; https://nofacetube.com/guides/youtube-inauthentic-content-policy/). Relevant to a pipeline with stock footage + AI voice: vary structure (playbook already says so), add sourced original analysis, and check the official YouTube policy page.

## 5. Shorts

- Length: up to 3 min since Oct 2024 (REPORTED, https://www.argil.ai/blog/how-long-can-youtube-shorts-be). Vertical 9:16 needed. One vendor dataset (5,400 Shorts) says 30-60 s performs best (REPORTED weak, https://piktochart.com/blog/how-long-youtube-shorts/). Sources disagree on a copyright-claim rule for Shorts >1 min (changes dated Sept/Oct 2026, unconfirmed): keep Shorts under 60 s to be safe, and use only royalty-free music or none.
- Cut-from-long vs standalone: I found no data on conversion or on repurposed vs native performance. Reasoning: a 16:9 section cut with no re-hook starts mid-thought and fails the Shorts first-second test. Standalone hooks written as 25-45 s scripts (hook line, one surprising fact, loop-back to question) from the same research are likely better, and cost one extra LLM call, not extra footage. Mixed rule: generate Shorts text from the video script's most surprising facts, re-voice them in 9:16 with big captions.
- Do Shorts help long-form? Evidence is thin. Creator blogs say Shorts viewers convert to long-form at a low rate and Shorts RPM is tiny (https://kompozy.io/creator-growth/grow-youtube-with-shorts , REPORTED). Shorts do not add to long-form watch hours (https://1of10.com/blog/youtube-partner-program/). Their main value here is subscriber count (1,000 subs gate) and a pointer to the long video; link the full video in the pinned comment / related-video field.

## 6. Cadence and YPP

YPP thresholds (REPORTED across vidIQ, SEJ, others; official page not read directly):
- Now: 1,000 subs + 4,000 public watch hours (12 months) or 10M Shorts views (90 days); 500 subs tier = fan funding etc. only (https://support.google.com/youtube/answer/72851 ; https://vidiq.com/blog/post/youtube-partner-program-changes-2027/).
- From 1 Feb 2027 (REPORTED, announced ~Aug 2026; primary not confirmed): 1,000 subs + 8,000 hours (365 days) or 20M Shorts views (90 days); new activity test (https://www.subsub.io/blog/youtube-monetization-requirements ; https://streamer.guide/blog/youtube-partner-program-2027-monetization-changes ; https://creaticalc.com/blog/youtube-partner-program-changes-2027). The channel is not yet launched, so it falls under the 8,000-hour bar.

Arithmetic (my calculation): 52 videos/yr x 7 min. 8,000 h = 480,000 minutes. At ~40% average viewed on 7 min = ~2.8 min per view, need ~171,000 long-form views in 12 months, i.e. avg ~3,300 views per video across all 52, or realistic with slow start: heavy back-loading. Also 1,000 subs. Reaching ~95K avg views is Casual Navigation after 800+ videos, not a benchmark for year 1. Typical small faceless channels get hundreds to low thousands of views per video in the first months (no sourced benchmark; UNVERIFIED). Verdict: 1/week is a low-probability path to YPP in 12 months (my estimate roughly 15-25%, conditional on at least one video breaking out). It is feasible only if one or two videos outlier. Cadence alone is not the lever; topic and packaging selection are. Don't increase long-form cadence beyond what quality allows (templated mass output risks the inauthentic-content policy).

## 7. Recommended plan

1. Format: one 8-10 min long video per week, 3 series from playbook; every title a question or "Why X" with a concrete object. Chapters auto-generated from section timestamps (0:00 first, >=3, >=10 s each).
2. First 10 topics (mix of proven curiosity and home-ground gap): "Why are ships painted red below the waterline?"-type hull/ship questions (proven pattern, but do not copy; pick adjacent: why container ships have bulbous bows, how a ship's anchor works, why ships fly flags of Panama/Liberia); "How a T-shirt gets from Chattogram to a US shelf"; "Where old ships go to die (Chattogram/Alang ship-breaking, causes and rules, no gore)"; "How a container port crane decides which box moves next"; "Why shipping one container costs what it does"; "How the Suez canal / Panama canal locks work"; "Who actually crews your cargo ships"; "How undersea cables are laid". Order by outlier score from the weekly script.
3. Topic engine: run the section-2 script weekly (about 200-2,000 units), output top 15 outlier topics for owner to pick in 2 minutes.
4. Thumbnails: script generates 3 candidates from a template (one stock still, 3-4 word headline, high contrast); owner uploads A/B/C via Test & Compare when time allows, else uses A. Use 1280x720 min.
5. Shorts: 2-3 per week, standalone scripts (25-45 s, under 60 s), 9:16, big captions, hook in first 2 s, pinned comment with long-video link. Do not just cut sections.
6. Retention rules in the script prompt: question-in-title answered tease in first 15 s, no intro bumper, visual change every 5-10 s, vary structure.
7. Measure after 8-10 videos: avg view duration %, first-30-s retention, CTR; kill formats under 35% average viewed.
8. Expectations: YPP in 12 months is unlikely at one video/week without an outlier; plan for 18-24 months or a breakout. Check primary YouTube pages (YPP, inauthentic content policy) before launch.

## Sources (index)
- https://developers.google.com/youtube/v3/determine_quota_cost
- https://support.google.com/youtube/answer/13861714
- https://support.google.com/youtube/answer/16391400
- https://support.google.com/youtube/answer/9884579
- https://support.google.com/youtube/answer/72851
- https://vidiq.com/youtube-stats/channel/@casualnavigation/
- https://playboard.co/en/channel/UC5_HIscbiDZM0dMX-nCksuA
- https://open.subsub.io/channels/wendoverproductions/view
- https://rosetta.to/u/wendoverproductions/how-ocean-shipping-works-and-why-it-s-broken
- https://www.subsub.io/blog/youtube-monetization-requirements
- https://vidiq.com/blog/post/youtube-partner-program-changes-2027/
- https://outlierkit.com/blog/youtube-rpm-finance-niche
- https://www.argil.ai/blog/how-long-can-youtube-shorts-be
- https://www.vidpal.ai/blog/how-to-improve-retention-on-faceless-videos-2026
- https://air.io/en/monetization/youtube-monetization-policy-changes-2026-a-complete-dated-timeline
