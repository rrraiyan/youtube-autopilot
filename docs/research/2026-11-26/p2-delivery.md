# P2: Delivering AI-made reels inside Bangladeshi publishers' apps and sites (research, 2026-11-26)

## Method and limits (read first)
- Only WebSearch worked. WebFetch and curl failed because the session network blocks developers.cloudflare.com, docs.bunny.net, mux.com, services.prothomalo.com and similar hosts. No primary page was opened by me.
- Every fact below is therefore REPORTED: it comes from a search-result summary that cites the URL given. Prices must be re-checked on the vendor page before a quote goes to a customer.
- Items marked ESTIMATE are my own arithmetic or assumptions. Items marked UNVERIFIED are from background knowledge and were not found in search.
- To make the primary pages readable, allow these hosts in the session network: developers.cloudflare.com, docs.bunny.net, www.mux.com, aws.amazon.com, services.prothomalo.com.

## 1. What Bangladeshi publishers offer today

Prothom Alo
- Facebook: "20+ million followers" in its own 2025 sales kit. REPORTED, https://services.prothomalo.com/widgets/prothom_alo_sales_kit-2025-v2.pdf. A HackerNoon profile gives an older 15M+.
- YouTube: main channel about 5.9M subscribers and about 41k videos (SPEAKRJ, updated June 2026, https://www.speakrj.com/audit/report/ProthomAlo/youtube). Other trackers show about 6M. REPORTED.
- Android app: main app in the 1,000,000+ install bracket, 3M downloads across 3 apps (AppBrain, https://www.appbrain.com/dev/Prothom+Alo/). This is a third-party estimate. REPORTED.
- Video history: mobile journalism programme started in 2016 to raise video output (https://www.journalism.co.uk/bangladeshi-newspaper-prothom-alo-is-training-its-reporters-in-mobile-journalism-to-increase-its-video-output/). REPORTED. It won INMA South Asia best-in-region in 2025, plus a Silver for an investigative documentary in "Best Use of Video" (en.prothomalo.com). REPORTED.
- The English site has a /topic/Video page and AMP "story" URLs (https://en.prothomalo.com/topic/Video). I found no in-app vertical or shorts feed and no named player vendor. NOT FOUND.
- Paywall: the e-paper has been paid since 2018. It was a hard paywall at launch, and INMA later described a revised subscription model with a redesign (https://www.inma.org/blogs/Product-and-Tech/post.cfm/prothom-alo-s-e-paper-overcomes-challenges-with-strategic-subscription-model-user-focused-redesign; https://futurestartup.com/2018/08/05/prothom-alo-launches-paid-subscription/). Website news is free, and I did not find evidence of a news-site paywall. REPORTED.
- Chorki: a subscription OTT service run by a Prothom Alo subsidiary, Mediastar (Wikipedia). It shows the group can run paid video. REPORTED.
- AI: Editor Matiur Rahman told staff at the 28th anniversary that Prothom Alo should become an "AI-driven organisation" (https://www.thedailystar.net/news/bangladesh/news/prothom-alo-celebrates-28th-anniversary-4316001). The date was not shown. REPORTED. I found no published AI policy. Its fact-check desk actively debunks AI election deepfakes (https://en.prothomalo.com/bangladesh/politics/oxsmab654y), so the editors are sensitive to synthetic media.
- Unconfirmed claim: an INMA headline about "285.7 million views" from video-first election coverage appeared in search results (https://www.inma.org/blogs/social-media/post.cfm/prothom-alo-s-video-first-social-media-first-election-coverage-strategy-receives-285-7-million-views). The summary tool could not confirm the details. Treat the claim as UNVERIFIED, but it signals that video is a stated strategy.

Other publishers
- Daily Star: has a YouTube channel (https://www.youtube.com/channel/UCKSJ5rTXq-pYgAmAOhVS_zQ/videos). Nothing found on in-app video.
- bdnews24: described as Bangladesh's first 24/7 bilingual portal (Wikipedia). One search summary said its site was reported offline. This is unclear, so confirm before pitching.
- Kaler Kantho: owned by East West Media Group (Bashundhara), which also owns Daily Sun, Bangladesh Pratidin and Banglanews24.com. This suggests one group deal could cover several titles. REPORTED, Wikipedia.
- Dhaka Post: nothing found.
- Gap: no vendor or player stack was identified for any of them. Run the audit in week 0 of the pilot: open each app and site, then check network calls for HLS or MP4, and for YouTube embeds.

Market context
- Mobile median download is about 37-41 Mbps (Ookla via DataReportal, https://datareportal.com/reports/digital-2026-bangladesh; World Bank rank 91 of 103). REPORTED. Sources disagree and Ookla figures swing by month.
- Subscribers: 189.8M mobile and 135.9M internet users at June 2026 (BTRC, via a search summary). REPORTED. DataReportal's Kepios figure is far lower (82.8M internet users), so treat both with caution.
- Implication: median speeds are fine for 720p, but the tail is poor. Ship a 360p or 480p rung and an adaptive ladder.

## 2. Integration models

Trend (REPORTED)
- Publishers are adding on-site vertical feeds. CNN has a vertical feed at the top of its mobile app, the NYT has a Watch tab, and WSJ launched a vertical push on its app (https://digiday.com/media/media-briefing-publishers-turn-to-vertical-video-to-compete-with-creators-and-grow-ad-revenue-in-2026/).
- JWX (ex-JW Player) launched Vertical Video on 2026-02-19: a swipeable full-screen feed embedded with one line of JavaScript (https://jwx.com/news/jwx-launches-vertical-video).
- Time runs vertical videos on most article pages through Media.net's "Bytes". Editors approve every video in a dashboard before it goes live (https://www.admonsters.com/making-on-site-vertical-video-work-for-publishers-engagement-and-ad-revenue/). A sponsored Digiday piece claims 25-40% CPM premiums.
- Bytes reports 3-5% of viewers return to the article after a vertical summary. This is vendor-sourced.

Models compared

| Model | Examples | What the publisher builds | Pilot speed | Control and lock-in |
|---|---|---|---|---|
| (a) Content feed: JSON, MRSS or webhook, with the publisher's own player | Dailymotion, Glomex, Ex.co (MRSS and CMS plugins, UNVERIFIED detail) | Native UI or player work in the app and site (1-3 dev weeks per platform) | Slowest to start, best long term | Highest control, lowest lock-in, best for the publisher's ads |
| (b) Embeddable web component or iframe widget | JWX one-line embed, Firework web widgets, Tolstoy (Shopify-first) | One script tag or WebView, close to no dev work | Fastest: days | The vendor owns the player, so analytics and ads are partly vendor-owned |
| (c) Native iOS or Android SDK | Firework iOS and Android SDKs with feed, inline and fullscreen widgets (https://docs.firework.com/firework-for-developers/android-sdk/integration-guide/getting-started; https://github.com/loopsocial/firework_ios_sdk) | App release cycle (store review, 2-6 weeks) | Slow, and heavy for a small vendor | Best UX, but the SDK is a dependency |
| Google Web Stories (AMP stories) | Open standard, publishable from the CMS | Template only | Fast for web | Good for search and Discover reach, but it is not an in-app feed. UNVERIFIED, nothing found in search |

Notes
- I found no Glomex, Ex.co, Vidazoo, Taboola or Outbrain video documentation in search. Their details are UNVERIFIED.
- Firework and JWX are built for large budgets. Whether they would serve a small Bangladeshi vendor is untested.
- What publishers prefer: a drop-in embed they can switch off, and editor-in-the-loop approval. The fastest pilot is (b) plus a small slice of (a).
- A good hybrid for a small team: expose a JSON feed (reel id, HLS URL, poster, captions, source article URL, AI label flag, status) and also ship one framework-free web component, `<reels-feed>`. App teams can load it in a WebView on day one, then later use the same JSON feed to build a native screen. This avoids a custom SDK.

## 3. Hosting and delivery cost (HLS short video)

Assumptions (ESTIMATE)
- Reel length is 45 s, so 0.75 min per view. I assume full watch as a conservative upper bound.
- 720p at about 1.5 Mbps is about 8.4 MB per view. 1080p at about 3 Mbps is about 17 MB.
- 1M views is about 750,000 delivered minutes and about 8.4 TB (720p). 10M views is about 7.5M minutes and about 84 TB (720p).
- Feeds prefetch the next reel, which can add 30-50% to bytes. Per-minute vendors bill only counted minutes, while per-GB vendors bill every byte.
- Storage: 300 new reels per month, about 225 min per month, about 2,700 min after a year. This is negligible everywhere.

Published rates (REPORTED, with source)
- Cloudflare Stream: $5 per 1,000 minutes stored (prepaid) and $1 per 1,000 minutes delivered. The docs page is dated 2026-09-01 (https://developers.cloudflare.com/stream/pricing/).
- Bunny Stream: Standard network Asia and Oceania is $0.03/GB (Europe and North America $0.01, Middle East and Africa $0.06). Storage is $0.01/GB per region. Encoding is free on the standard tier (https://docs.bunny.net/stream/pricing). A cheaper "Volume" network is claimed at $0.005/GB by a third party, with far fewer Asia locations. UNVERIFIED.
- Mux: delivery $0.0008 per minute at 720p, $0.001 at 1080p, with the first 100,000 delivered minutes free. Storage is $0.0024 per minute per month. Basic input is free. Prices dropped in July 2025 and again in 2026 (https://www.mux.com/docs/pricing/video, plus third-party summaries). One source quoted older, higher rates, so conflicting.
- AWS CloudFront: about $0.12/GB (Singapore and most of Asia Pacific) and $0.109/GB (India) for the first 10 TB, with 1 TB per month free (2021 AWS announcement, https://aws.amazon.com/about-aws/whats-new/2021/05/cloudfront-price-cut-india-apac). Higher volume tiers were not found. MediaConvert Basic tier: from $0.0075 per output minute (SD AVC) and about $0.015 (HD) in US East, 2018 launch rate. Treat as dated.
- Cloudflare R2: $0.015/GB-month, Class A $4.50 per million, Class B $0.36 per million, no egress fee, free tier of 10 GB, 1M Class A and 10M Class B (https://developers.cloudflare.com/r2/pricing/).

Monthly cost table (ESTIMATE, delivery plus storage plus encoding, USD)

| Option | 1M views/mo, 720p | 10M views/mo, 720p | 10M views, 1080p | Ops effort |
|---|---|---|---|---|
| Cloudflare Stream | about $765 ($750 delivery + about $14 storage) | about $7,515 | same (billed per minute, not by resolution) | Very low |
| Bunny Stream (Asia $0.03/GB) | about $255 | about $2,520 | about $5,100 | Very low |
| Bunny Stream, Volume network (if usable in BD) | about $45 | about $450 | about $900 | Low, latency risk |
| Mux (Basic) | about $520 (after 100k free min) | about $5,900 (volume discounts likely) | about $7,400 | Very low |
| AWS MediaConvert + CloudFront | about $900 (7.4 TB billable at $0.12) plus about $10 encoding | about $8,000-10,000 (tier prices for Asia not found) | about $15,000+ | Medium (several services) |
| Self-packaged HLS on R2 behind Cloudflare CDN | about $2-10 | about $5-30 (storage plus Class B on cache misses) plus encoding box $20-60 | same | Medium-high: you run FFmpeg, packaging, signed URLs, cache rules |

Caveats on the R2 line
- Cost is dominated by your own encoding compute (a small VPS or spot instance running FFmpeg) and engineering time, not by delivery.
- Cloudflare's CDN terms limit serving large video from ordinary plans unless the content comes from R2, Stream or Images. I recall R2 behind a custom domain being the permitted route, but I did not verify this. UNVERIFIED, read the current Service-Specific Terms before relying on it.
- Cache hit rate is high for a hot feed, but the long tail of old reels will go to R2. Class B cost stays small (10M views at about 15 requests each is about 150M requests, about $50 even with zero caching).
- Cloudflare has a Dhaka point of presence (UNVERIFIED), and I did not verify Bunny PoPs in Bangladesh. Local ISP peering decides real latency and rebuffering. Measure on Grameenphone, Robi, Banglalink and a fixed ISP before choosing.

## 4. Monetization

- Ad serving: Google Ad Manager supports VAST up to about 4.2 (partial), and the IMA SDK handles request, parsing, tracking and VMAP. Players that skip IMA must do this themselves (https://support.google.com/admanager/answer/7358411, https://support.google.com/admanager/answer/9242172). There is an Ad Manager setting for short or skippable ads in short-form video. REPORTED. I found no documented standard for vertical in-feed ad units. A common pattern is one ad slot after every 3-5 reels. ESTIMATE.
- Local rate card: Prothom Alo's 2025 sales kit lists outstream video at CPM Tk 200 (about $1.65 at roughly 120-122 Tk per USD, my conversion). REPORTED, negotiated direct-sale rate (https://services.prothomalo.com/widgets/prothom_alo_sales_kit-2025-v2.pdf).
- Programmatic rates: third-party YouTube estimates for Bangladeshi viewers are RPM of about $0.50 (range $0.20-1.20) and CPM of about $1.00 (https://ytmoneycalculator.com/blog/youtube-earnings-bangladesh/). REPORTED, modelled, and from YouTube not publisher inventory. Expect open-market video CPM in Bangladesh of roughly $0.3-1.5. ESTIMATE.
- Global comparison: the only search figure is the sponsored claim that Time gets a 25-40% premium for vertical over display. I did not source a global video CPM average. I recall US/Western video CPMs of roughly $8-25, which is UNVERIFIED. The gap versus Bangladesh is therefore roughly 10-20x.
- Digiday research: video ads rank fifth among publisher revenue streams in 2026. Open-web programmatic buying for vertical video has no standard process. REPORTED (older Digiday piece, may be outdated).
- Revenue sketch at 10M views per month (ESTIMATE): one ad per 4 reels gives 2.5M ad slots. At 60% fill and $1.0 CPM that is about $1,500. If all were direct-sold at Tk 200 ($1.65) it is about $4,100. Sponsored reel series (for example a "presented by" daily brief) is the likelier upside.
- Consequence: at Bangladeshi CPMs, ad revenue of about $1.5-4k per month at 10M views is below the cost of Cloudflare Stream ($7.5k) or Mux ($5.9k), about equal to Bunny ($2.5k), and well above R2 self-hosting. Hosting choice therefore decides whether the publisher's ad business cases work. This is the main commercial argument for the self-packaged route at scale.
- Engagement metrics publishers care about: reel starts, 3-second view rate, completion rate, average watch time, swipe-through depth, time in app or on site per session, click-through to the source article (Bytes claims 3-5% return to article), shares, and subscription or newsletter conversion. Log these through the publisher's own analytics (GA4 or Firebase) as well as your dashboard, so the publisher owns the data.

## 5. Precedents, results and backlash

Positive or neutral
- Time: vertical videos on most article pages through Media.net. "Engagement time is far greater" than text only, no figures (Digiday link above). REPORTED.
- Trusted Media Brands via Media.net Bytes: 3-5% return-to-article rate, with human editor approval in a dashboard (AdMonsters link above). REPORTED, vendor interview.
- DeepReel's claim of "30% higher engagement" has no named source. Ignore.
- Not found in search: Reuters, BBC, NYT, Times of India or other Indian publishers using AI article-to-video, and Wochit or Glomex customer results. Say so plainly in sales material. Do not invent them. A follow-up search per outlet is needed.

Backlash and trust (2026)
- Google's tool that converts news stories to TikTok-style videos was tested by reporters, who said a 72-second video missed or inaccurately reflected their reporting (https://san.com/cc/reporters-weigh-in-how-well-did-ai-generated-video-retell-their-news-stories/). REPORTED.
- McClatchy's AI video was "roundly rejected" across platforms, per Poynter's description (https://www.poynter.org/commentary/2026/why-cant-newsroom-leaders-just-be-normal-about-ai/), and its AI repackaging plans angered reporters over bylines (https://www.niemanlab.org/2026/11/after-gutting-newsrooms-mcclatchy-plans-to-rebuild-itself-around-ai/). REPORTED.
- USA Today Co. paused its AI DeeperDive summaries after factual errors and byline removal protests. REPORTED, via a journalismpakistan summary.
- Trusting News: 94% of news consumers want AI use disclosed, but 42% report lower trust when it is disclosed (https://www.wosu.org/2026-02-06/people-want-journalists-to-say-when-they-use-ai-but-trust-drops-when-they-do). Only 19% were comfortable with AI news presenters. REPORTED. This is a tension to design for: label clearly but keep the output factual, sourced and human-approved.
- Local context: Prothom Alo and Daily Star run fact-checks on AI deepfakes (https://www.thedailystar.net/tech-startup/news/they-look-voters-theyre-ai-4087641), so synthetic video from a vendor is sensitive for them.

## 6. Contract and compliance a newspaper will expect

From the sources
- CNTI (Feb 2026, 52 newsrooms in 12 countries): newsroom AI policies prioritise transparency about AI use, human supervision and human verification. Almost none address vendor evaluation, contracting or monitoring, and most come from the Global North (https://cnti.org/reports/newsroom-policies-for-ai-in-journalism-2/). REPORTED. This means Bangladeshi publishers will likely write terms ad hoc, so offering a ready checklist helps close the deal.
- Legal environment: the Cyber Security Act 2023 was replaced by an ordinance in May 2025 (named Cyber Protection or Cyber Security Ordinance in different sources, later reported as an Act in 2026). Rights groups say defamation exposure persists (https://www.hrw.org/news/2025/02/25/joint-statement-emerging-digital-laws-bangladesh). A Personal Data Protection Ordinance 2025 was approved in October 2025, with enactment status unclear. REPORTED. Confirm both texts with Bangladeshi counsel before signing.

What to put in the contract (my recommendations, ESTIMATE where noted)
1. Editorial control: a human editor approves every reel before publication. The default mode is "draft to approve", and the publisher has a one-click takedown and kill switch. Keep an audit log of who approved what and which source article version was used.
2. Fidelity: the script must come only from the article text (no outside facts), show headline and byline attribution on screen, and keep a source link. Run an automated check that every number, name and quote in the script appears in the article. Offer corrections propagation: when the article is corrected or updated, the reel is auto-flagged or pulled.
3. AI disclosure: a visible "AI-assisted video" label on the reel and in the feed metadata, in Bangla and English, with the publisher choosing the wording. No synthetic faces or voices imitating real people, and stock or archive imagery marked as such. Flag generated imagery.
4. Liability: the publisher stays the editor and publisher of record. Vendor warrants it will not add content not in the article and carries indemnity for its own tool failures and IP infringement (music, images, fonts). The cap is usually 12 months of fees (negotiable). Check the Bangladeshi criminal defamation exposure with counsel.
5. Data: no reader personal data collected beyond anonymous analytics. If the SDK or widget collects device identifiers or ad identifiers, document them. Publisher owns content, output videos and analytics. Data stored in a named region, with deletion on termination. Align with the PDPO once its status is clear.
6. SLA: target 99.9% for feed and playback (CDN-backed), with the publisher's page degrading gracefully (feed hidden if the widget fails, never blocking the article). Define 4-hour response to takedown requests, with a human escalation contact (in my view, 24/7 for breaking news). Credits for downtime. These figures are my suggestions, not from sources.
7. Security: signed URLs or hotlink protection, tokenised API keys, and backup of source files. Exit clause: the publisher can export all reels and the MP4 originals.
8. Ads and revenue: the publisher keeps its own Ad Manager account and ad slots. Vendor takes a SaaS fee, optionally a revenue share on sponsored reels. No vendor-inserted ads without consent.

## Recommendation

Pilot (4-6 weeks, one publisher, ideally Prothom Alo's website plus mobile web or a WebView in the app)
- Integration: model (b) plus a thin (a). Build a JSON feed (HLS URL, poster, captions, article URL, AI-label, status) and one `<reels-feed>` web component or iframe the publisher can drop into a section or the app WebView. Add an editor approval dashboard so nothing publishes unreviewed. No native SDK yet. Publisher-side work: one script tag, and one WebView screen. Add events to the publisher's own analytics.
- Hosting: Bunny Stream with a Cloudflare Stream comparison in week 1. Bunny's per-GB Asia rate (about $0.03/GB) is about one third of Cloudflare Stream's price at 720p, encoding is free, and the API is simple. Run a latency and rebuffer test from Bangladeshi mobile networks on both before committing. Both are tiny at pilot scale: at 200-500k views per month, about $50-130 on Bunny, or about $150-375 on Cloudflare Stream. ESTIMATE.
- Scope: 30-60 reels per week, Bangla only, human approval, AI label on, 480p/720p ladder. Success metrics to agree up front: completion rate, 3-second view rate, click-through to article, return rate, and editor time per reel.

Production at 10M views per month
- Integration: keep the JSON feed and web component, and add native Android and iOS reel screens built by the publisher's app team from the same feed (or a thin SDK wrapper once two publishers ask for it).
- Hosting: self-packaged HLS (480p/720p, short segments) on Cloudflare R2 behind Cloudflare CDN with signed URLs, once the Cloudflare terms and Bangladeshi latency are verified. Estimated hosting cost about $30-100 per month plus about $50-100 for encoding compute, against about $2,500 on Bunny, about $5,900 on Mux, or about $7,500 on Cloudflare Stream. Keep Bunny Stream as the managed fallback, and design the packaging pipeline so the origin can be swapped.
- Why: at Bangladeshi CPMs ($1-1.65), 10M views yield roughly $1.5-4k of ad revenue per month, so delivery has to cost a small fraction of that. Per-minute managed services only work if sponsorship income dominates.

Main risks: no verified publisher appetite or vendor stack for any target yet (audit week 0); editorial trust and backlash if reels are inaccurate (so keep human approval, labels and article-grounded scripts); unclear data-protection and cyber-law status; Cloudflare CDN terms and Bangladeshi peering unverified.
