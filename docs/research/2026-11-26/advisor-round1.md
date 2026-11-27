# Advisor, round 1: critique of the draft, premise challenge, recommendation

Date 2026-11-26. I read README.md, HANDOVER.md, playbook.md, the design doc, the Phase 2 plan, all of `src/autopilot/*.py` and both workflows. I ran the tests read-only (`87 passed, 1 skipped`) and checked the locked Kokoro and misaki sources. I changed nothing in the repo.

---

## 0. Verdict in five lines

1. The draft finds the right problems but presents them as a flat list of about 40 items of equal weight. It ranks nothing, recommends nothing and puts existential issues next to cosmetic ones (a duplicated constant, `responseSchema`). It reads like an audit. It needs to read like a decision.
2. The core problem is the product, not the plumbing. Three things in the current output decide YouTube Partner Program (YPP) review and retention, and all three are below the bar: the script is a one-shot summary of Wikipedia intros, the visuals are one looping stock clip per minute, and the packaging (title and thumbnail) is an afterthought.
3. The "autopilot" premise is wrong for this owner. Uploads are by hand and approval is mandatory, so the owner's minutes go on judgment and uploading. Automation cannot remove those minutes, and should not. Phases 3 to 7 automate the parts that matter least.
4. Recommendation: a **studio assistant, not an autopilot**. Claude (already paid for) does research and writing. The owner decides the 20% that counts: topic and packaging, the hook, script sign-off, and optionally their own Bangladesh footage. Visuals become **map- and data-led explainers** built from programmatic scenes, with stock footage as support. Publish fewer, better videos.
5. Most important next step: **make one pilot video in that format before building any more infrastructure**, and make it the acceptance spec the pipeline must reproduce.

---

## 1. Critique of the draft

### 1.1 What the draft gets right and should keep (most important first)
- A1 (inauthentic-content exposure), A6 and A7 (infrastructure before market test), D1 (looping clips), C2 (narration not fact-checked), B1 (weakest model in one shot), A2 (no thumbnail) and F1 (no resume or re-render) are the real findings. They should be the top of the document, not spread through it.

### 1.2 Where the draft is wrong, overstated or framed badly

| Item | Problem |
| --- | --- |
| A1 "EXISTENTIAL" | It is existential for the **current format**, not for the project. YouTube's rules do not ban AI voice or stock footage. They target mass-produced, templated, low-variation content and reused material without significant original value. Say "existential unless the format changes" and name the fix. Also: the draft dates the policy July 2025, while the design doc says "tightened July 2026" and cites a 2026 article. Both may be true (the July 2025 rename from "repetitious" to "inauthentic", then 2026 enforcement). R1 must settle this, because the design's risk section rests on it. |
| A5 Shorts "59 s cap may be outdated" | It is outdated: Shorts have allowed up to 3 minutes since October 2024. It also doesn't matter: longer Shorts are not better. The real Shorts problems are no hook, a mid-video excerpt that depends on earlier context, and centre-cropping a 16:9 stock clip to 9:16, which throws away about 68% of the frame. |
| B1 | Framed as a model problem. It is an **input problem** first. `SOURCE_CHARS = 6000` times 3 Wikipedia search hits means about 3,000 words, mostly article leads. Even the best model fed that will write a Wikipedia summary. Merge B1, B5 and C1 into one finding: "research input caps script quality; the angle in the playbook cannot be met from these sources." |
| B2, B3, E5, F2, C3, D4 | Real but minor. B2 and B3 become moot if Gemini stops being the writer. Move them to an appendix. They distract from the decisions. |
| B4 (repair failed quotes by fuzzy match) | I disagree as written. Swapping in the nearest exact span makes the **gate** pass without making the **claim** true. That is gate-gaming. Do it only together with an entailment check that the claim text is supported by the repaired span. |
| C4 similarity check | The draft says it is a no-op in the cloud. It is also nearly meaningless locally: 5-word-shingle Jaccard above 0.5 between scripts on different topics will essentially never fire. The real sameness risk is structural (the same opening type, section rhythm, visual grammar and closing). Track that instead: record structure type, opening type and visual mix per video, and stop repeats. |
| D1 to D4 | Correct, but the implied fix (rank stock clips better) is polishing the wrong format. The structural fix is **beat-level visual planning** (a new visual every 4 to 8 seconds, of several types), and that changes the data model. Do only the cheap stock fixes (dedupe, several clips per section, no loops) and put the real effort into maps and data scenes. |
| E1 to E4 | Polish. One concrete better design: build one master audio track first (sections plus pauses, loudness-normalised once to about -14 LUFS, later a music bed with ducking), render video segments without audio, then mux once. That fixes E3, the clicks at joins in E4 and the music problem in one move. |
| H2 | "Approves every video means watching 7 minutes on a phone — fine." This misses the larger point: **approval is at the wrong stage**. Reviewing a 1,200-word script takes about 5 minutes and changes cost nothing. Reviewing a finished video takes longer, and every change means a re-render. Move the main human gate to script and storyboard; the final watch is only a sanity check. |
| A8 | Agree it looks like a rumour; leave it to R1. |
| Test count | 87 passed and 1 skipped (88 tests); both docs are slightly loose. Trivial. |

### 1.3 What the draft misses

1. **Packaging first.** The pipeline goes topic → script → title, with the title a by-product of the script call. Successful channels do it the other way round: idea → title and thumbnail concept (tested against demand) → a script that pays off that promise. This is the biggest strategic gap in both the code and the draft.
2. **The angle cannot be delivered, and the gate hides the hallucination this causes.** The playbook tells the model to tell the story "from the producing end... Chattogram, ship-breaking yards". English Wikipedia leads rarely support that. The script gate checks only the `claims` list. The most likely failure is therefore invented local detail in the narration, sitting next to genuine but unrelated Wikipedia quotes, and every check passes. Shipping audiences include many working mariners who enjoy correcting errors in the comments. Unchecked narration is a reputation risk, not only a policy risk.
3. **The owner's location is the strongest asset, and the design leaves it out.** A person in Bangladesh can supply what no AI-slop channel has: original footage (rivers, launch terminals such as Sadarghat, ferries, the outside of ports, garment districts), local knowledge and a credible first-person angle ("Where your $5 T-shirt starts"). Even 20 to 40 seconds of original footage per video changes both the originality case and click-through rate (CTR). This depends on the owner's location and willingness, which are not yet known. Filming restrictions at ports and ship-breaking yards must be checked first.
4. **Option C was rejected for a reason that is no longer true.** The design rejected "Claude as the brain" because "the PC must stay on". Claude Code cloud sessions (claude.ai/code, usable from a phone, with scheduled tasks) and `claude-code-action` with a subscription token both run without the owner's PC. The best available writer is already paid for. That reopens the main architecture decision. The draft hints at this in B1 but doesn't follow it through.
5. **Burned-in captions on the long video.** Twelve-word burned captions over stock footage is a visual signature of low-effort AI channels, and it is unusual in calm documentary explainers. Long-form: no burned captions; upload an exact `.srt` (the script text is known exactly). Shorts: big, word-level burned captions.
6. **Phone-unfriendly hand-off.** `metadata.json` holds the description as a JSON string, so a phone viewer shows literal `\n` sequences. Output `description.txt` (with chapters) and `title.txt`. Add `-movflags +faststart` so a video served from a GitHub Release or Drive streams on a phone without downloading 200 MB first.
7. **Audio format.** Kokoro outputs 24 kHz mono and nothing upsamples it, so the AAC is 24 kHz mono. YouTube recommends 48 kHz stereo. It matters once music is added. Set `-ar 48000 -ac 2 -b:a 192k`. Also check the owner's Windows log for the Kokoro warning "EspeakFallback not Enabled: OOD words will be skipped". The locked misaki 0.9.4 bundles espeak-ng for Windows through `espeakng-loader`, so it is probably fine, but if the fallback fails, place and ship names are **silently dropped** from the speech while still showing in the captions. A 10-second check. Either way, a pronunciation lexicon (Chattogram, TEU, Panamax, Malacca) is needed.
8. **No measurement plan and no decision rules.** "Publish 3 to 5 and read CTR and retention" is not a plan. It needs thresholds, a minimum sample, what to change when each threshold fails, and a kill or pivot rule (see section 4).
9. **The monetization maths.** 4,000 watch hours is 240,000 minutes. At about 10-minute videos with roughly 40% average view duration, that is about 60,000 long-form views in 12 months, or about 1,500 views per video across 40 videos. Most new faceless channels see medians of tens to a few hundred views per video. The outcome rests on a few breakout videos, so **topic selection and packaging dominate, and volume does not.** The design should optimise for breakout probability per owner-hour.
10. **Channel-level presentation for YPP review.** Reviewers look at the channel as a whole: main theme, most-viewed videos, newest videos, About page and playlists. Branding, series playlists and a consistent visual identity are cheap and the draft doesn't mention them.
11. **The playbook may exclude the niche's biggest demand.** "No commentary on ongoing wars and attacks at sea" is sensible for advertiser safety. Applied strictly, though, it also forbids evergreen explainers pegged to news ("Why ships now sail around Africa", "How a chokepoint works"), which are the highest-demand topics in shipping. Allow factual, news-pegged explainers with no commentary on combatants. R7 should test this.
12. **No quality evaluation.** The 88 tests cover mechanics; nothing measures script quality. A fixed rubric (hook in the first 15 seconds, specificity, angle, a new fact per section, payoff of the title), scored by Claude as judge and calibrated against a few owner ratings, makes prompt and format changes measurable without spending owner time.

---

## 2. Challenging the premise

### 2.1 Is "autopilot" right for this owner?
No. Roughly, per video, the owner's time under any design is: choose a topic (5 min), approve the script (10), watch the result (7 to 10), upload, paste metadata and set the thumbnail (10). About 35 to 45 minutes, and the upload part cannot be automated (the audit is uncertain, and unaudited API uploads stay locked private). Full automation would save perhaps 15 minutes a week. It would cost months of building and add the largest risk (no human judgment on a channel whose monetization depends on looking human-authored). The goal should be **the most quality per owner-minute**, not the fewest owner-minutes.

So I would **cut or freeze** these: the Cloudflare dashboard, D1 and R2 (Phase 3), automated trend watch, the weekly self-rewriting playbook (Phase 4 "learning"; at one video a week the stats are noise for months), comment-reply automation (Phase 5: new channels get few comments, and automated replies risk spam flags), the API audit and auto-upload (Phase 6), and switching approval off (Phase 7: the largest risk for the smallest gain). Replace Phase 3 with GitHub-native pieces: a Release per video for the mp4, an Issue per video as the approval and notes thread, and the GitHub app on the phone.

### 2.2 Alternatives considered

| Model | Owner time per video | Originality case | Retention | Verdict |
| --- | --- | --- | --- | --- |
| A. Current: AI script + TTS + stock clips | about 30 min | Weak; this is the targeted pattern | Low (loops, generic shots) | Do not publish at scale |
| B. Same, but better stock ranking | about 30 min | Weak | Slightly better | Polishing the wrong thing |
| **C. Map- and data-led explainer: Claude-researched script, programmatic route maps, number cards and charts, varied stock and public-domain support footage, TTS** | about 40 to 50 min | Good: system-made graphics plus an authored angle | Good: proven format in this niche (logistics and geography explainers) | **Recommended core** |
| C plus original Bangladesh footage | plus 1 to 2 h a month, batched | Strong and hard to copy | Better CTR on "home ground" topics | Strong add-on if the owner lives near ports or rivers |
| C plus the owner's own narration | plus 30 to 45 min per video | Strongest | Unknown: depends on accent and delivery | The owner declined regular recording. Run one A/B test at most; don't build around it |
| D. Shorts-first map Shorts | about 15 min per Short | Medium | High in volume | As a funnel, yes; as the product, no (Shorts revenue per view is a few percent of long-form) |
| E. Long "calm documentary for sleep" format | low | Very weak; a top AI-slop category | Long watch time | Avoid |

### 2.3 Clear recommendation

**Run the channel as a map- and data-led explainer studio, with Claude as writer and a human editor-in-chief.**

- **Format:** long videos of 8 to 12 minutes. Programmatic visuals carry at least half the screen time: animated sea routes (`searoute` plus Natural Earth, which is public domain), location zooms, big-number cards and simple charts from free data (IMF PortWatch for chokepoint and port traffic, UNCTADstat, canal authority statistics). Stock and public-domain footage fills the gaps, with a new visual every 4 to 8 seconds and no clip looping. Keep one consistent brand look, which is normal branding and not "templated content". Vary the narrative structure.
- **Writing:** Claude through the owner's subscription (a cloud session or `claude-code-action`) does web research, stores the fetched sources, then writes outline → draft → self-critique against the rubric. Output is a **beat-level JSON plan** (narration, visual type and parameters, source quote for every factual assertion) that the existing Python pipeline renders. Gemini stays as a fallback or second checker.
- **Facts:** extend the existing quote gate (a good, cheap mechanism) from the `claims` list to the **narration**. Extract every factual assertion, map each to a stored quote, and add a deterministic number and name check with rounding tolerance.
- **The owner's 20%:** pick one of three packaged ideas (title plus thumbnail concept); edit the hook and read the script on a phone; pick or adjust one of 2 or 3 generated thumbnails (Canva is fine); watch the final at 1.5x; upload. Optionally, a monthly batch of phone B-roll.
- **Cadence:** start every two weeks. Go weekly only when the rubric passes and the owner spends under 20 minutes editing. Write each long video's 2 or 3 Shorts on purpose (hook first, built around a map, 25 to 45 seconds, linked to the long video); don't cut them from sections.
- **Infrastructure:** keep GitHub Actions for rendering, add a `--script` re-render path, a Release for delivery and an Issue for approval. Nothing on Cloudflare.

---

## 3. Single most important next step

**Make one pilot video in the recommended format before building anything else, and treat it as the spec.**

Concretely: pick a demand-proven topic (outlier research: small channels whose videos far exceed their subscriber counts); fix the title and thumbnail first; have Claude research and write it with beat-level visuals; render it with at least 3 or 4 programmatic map or number scenes and varied, non-looping footage; the owner edits the hook and approves the script. Then watch it next to the existing "How a container ship is loaded" output and score both on a written rubric. If it passes, publish it.

Why this comes first:
- Every other decision (which model, which infrastructure, which visual tools, cadence) depends on whether a video in this niche, made this way, can hold a viewer. The current output predictably fails on the three factors that decide YPP and retention. Automating it further multiplies a failing product.
- It is cheap: about 1 to 2 weeks of agent work and about 1 hour of the owner's time. Phase 3 as designed costs weeks and changes nothing a viewer sees.
- It produces a spec. The pipeline's job then becomes "reproduce this at under 45 owner-minutes", which is testable.
- Parts of the pilot can be done by hand (a hand-written beat plan, maps rendered by a one-off script) and automated afterwards. Prove the format first, then automate it.

Step zero, 10 minutes: the owner watches the existing video in full and writes down the three things they liked least. That calibrates their quality bar, which the design depends on and nobody has measured.

---

## 4. Ranked top 10 actions

Effort: S is under a day of agent work, M is 2 to 4 days, L is a week or more. Impact is on the goal of reaching monetization.

| # | Action | Effort | Impact |
| --- | --- | --- | --- |
| 1 | **Freeze Phases 3 to 7. Write the rubric and decision rules.** Rubric: hook in the first 15 s, a new fact per section, title paid off, no visual held longer than about 8 s, every assertion sourced. Decision rules (rough, for R7 to calibrate): after 6 long videos, impressions under about 1,000 per video at day 28 means a topic or packaging problem; CTR under about 3% means a thumbnail or title problem; average view duration under about 30% means a hook, script or visuals problem. Kill or pivot rule: after about 20 videos and 6 months, no video above about 5k views means change the niche or format. | S | High: stops wasted building and gives every later step a target |
| 2 | **Packaging-first topic engine.** A shortlist of 20 to 30 demand-proven topics from outlier research (YouTube search, the Data API within its terms, the Studio "Research" and "Inspiration" tabs once the channel exists), each with 2 or 3 title options and a thumbnail concept. The owner picks. | S to M | High: topic and packaging drive breakouts |
| 3 | **Claude as researcher and writer.** Web research → stored sources → outline → draft → self-critique against the rubric → beat JSON. Use the subscription through a cloud session or `claude-code-action`. Keep Gemini as fallback. Prompts must demand a cold-open hook, open loops and a payoff. | M | Very high: script quality bounds everything |
| 4 | **Beat-level data model and timing.** Replace "1 section = 1 visual_query" with beats of about 4 to 8 s, each with a typed visual (`map_route`, `map_locate`, `number`, `chart`, `stock`, `archive`, `owner_footage`). Time beats from Kokoro's word timestamps (`join_timestamps` exists in the locked Kokoro), which also fixes caption drift. | M | Very high: enables retention-grade editing |
| 5 | **Programmatic visual scenes:** route map with an animated vessel, location zoom, big-number card, bar or line chart, all in one brand style. Natural Earth plus `searoute`, rendered as frames with matplotlib or PIL, then FFmpeg. | M to L | Very high: the originality case, retention and channel identity in one |
| 6 | **Fact-check the narration**, not only `claims`: extract atomic assertions, require a stored quote for each, run a deterministic check of numbers, dates and proper nouns with rounding tolerance, and reject or flag before the owner sees it. | S to M | High: the "unchecked facts" anti-goal, plus credibility with expert viewers |
| 7 | **Resume and re-render:** write the script and plan to disk before voice and render; add `--script path` to re-render an edited script with zero LLM calls; skip stages whose outputs exist. | S | High: makes editing at the script stage practical |
| 8 | **Packaging outputs:** 2 or 3 thumbnail candidates (a frame or map plus 3 to 4 words, using PIL); `title.txt`, `description.txt` with chapters from beat times; an exact `.srt` sidecar; no burned captions on long-form; `+faststart`. | S to M | High: CTR, plus less upload friction for the owner |
| 9 | **Footage hygiene:** several clips per section, dedupe across the video, never loop, rank candidates by tags or by a vision model on the thumbnails, a Pixabay or Pexels fallback, public-domain sources (NOAA, US Navy and DVIDS, Prelinger), and an `owner_footage/` library the planner can choose from. | M | Medium to high |
| 10 | **Audio master:** one master WAV with pauses between sections, loudness normalisation at about -14 LUFS, 48 kHz stereo, a pronunciation lexicon, and a YouTube Audio Library music bed with ducking (licence-safe on YouTube). | S | Medium: ears decide early drop-off |

Next after these: purpose-written Shorts (M); GitHub-native review with a Release plus an Issue, and actually running `make-video.yml` once with the cache key fixed (S); channel branding, About page and series playlists (S, owner time 30 minutes once).

---

## 5. Research questions the eight agents are probably not covering

1. **Claude Code cloud sessions and scheduled tasks as the production brain and possibly the renderer.** Usage limits on the owner's plan tier; whether a cloud container can run Kokoro (CPU torch) and FFmpeg for a 10-minute video in reasonable time; how to deliver a 200 MB file (a GitHub Release via `gh`); triggering from a phone. R2 covers the GitHub Action route, not this one.
2. **A niche-specific competitive audit:** the top 20 to 30 shipping and logistics channels (big and small), their formats, outlier videos (views far above subscribers), how many AI-slop shipping channels already exist, and which topics have high demand and low supply. R7 may stay generic.
3. **YPP review evidence after mid-2025 for faceless TTS explainer channels:** approval and rejection reports, the reapply waiting period, and whether **reading or closely paraphrasing Wikipedia** falls under the "reused content" examples. I recall a "reading materials from websites or books" example but cannot confirm it.
4. **Bangladesh money logistics:** the AdSense PIN arrives by post (BD postal reliability, and the ID-verification alternatives); wire receipt and Bangladesh Bank rules for YouTube income, including any remittance incentive; US withholding through W-8BEN and whether the US–Bangladesh tax treaty lowers it; local income tax treatment.
5. **Licences for shipping data used in a monetized video:** IMF PortWatch, UNCTADstat, World Bank, Freightos FBX and Drewry WCI headline figures, Global Fishing Watch, Panama and Suez canal authority statistics.
6. **Licences and automation for satellite and 3D imagery:** Copernicus Sentinel-2 (free with attribution), EOX Sentinel-2 cloudless (later years are non-commercial, a gotcha), Landsat and NASA (public domain), and **Google Earth Studio**: free 3D flyovers of ports and canals, allowed in YouTube videos with attribution? And can its JSON project files be generated by the system?
7. **CC BY-SA share-alike** for Wikimedia Commons footage and images in a monetized video: does using them force the video's licence? Which Commons items are safe?
8. **Free reach multipliers:** YouTube auto-dubbing (eligibility before YPP?), multi-language titles and descriptions, the Shorts "related video" link, and the Studio Research and Inspiration tabs.
9. **Filming rules in Bangladesh** (port Key Point Installations, ship-breaking yards, drone permits) and whether a small original-footage library measurably helps CTR and retention for faceless channels.
10. **YouTube API Services policy for competitor and outlier tracking:** limits on storing public statistics (the refresh-or-delete-within-30-days rule) and quota cost (search at 100 units against 10,000 a day).
11. **Is the AI "altered or synthetic" disclosure required for TTS narration of factual content with stock footage?** The package currently sets `altered_or_synthetic: True`. If it is not required, the label may only cost trust.
12. **TTS fatigue:** how widely Kokoro's `af_heart` is used by slop channels (viewers recognise it), and evidence on TTS versus human voice for retention in explainers.

## 6. Questions only the owner can answer (ask before the pilot)

1. Which city do they live in, and how near is a port, river terminal or garment district? Would they film 1 to 2 hours a month on a phone?
2. Any shipping or trade background? Could they write or approve a 2-sentence angle and hook per video?
3. Would they voice even a 20-second cold open, or nothing at all? (Their decision stands; this is only to size the A/B test.)
4. Claude plan tier (Pro or Max): this sets how much research and writing the subscription can carry.
5. Upload from phone or PC, and the cost of mobile data per GB (200 MB per video plus Shorts).
6. Real weekly minutes available (30, 60 or 120?).
7. Does the YouTube channel exist yet, and under what name? Branding and the About page should match the format before the first upload.
