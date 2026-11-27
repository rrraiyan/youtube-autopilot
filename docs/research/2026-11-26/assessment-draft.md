# YouTube Autopilot: first-pass critical assessment (orchestrator draft)

Repo: /home/user/youtube-autopilot (read README.md, HANDOVER.md, playbook.md, docs/2026-11-16-design-and-action-plan.md, src/autopilot/*.py, .github/workflows/*.yml).
State: Phase 2 pipeline built (topic -> Wikipedia/--url sources -> one Gemini flash-lite call writes whole script as JSON with quoted claims -> checks -> Kokoro TTS per section -> one stock clip per section (Pixabay/Pexels first hit) -> FFmpeg per-section render with burned SRT captions -> concat -> 2-3 vertical Shorts cut from sections -> metadata.json). 87 tests pass. One real run on Windows: 6m47s video, 2 Shorts, 3.2 min, 2 AI calls. Nobody has watched it fully. Owner: Bangladesh, little time, $0 budget, has a Claude plan. Niche: shipping and sea trade, US/UK audience.

## A. Product / strategy (biggest risks)

A1. EXISTENTIAL: the output is the exact pattern YouTube's "inauthentic content" (July 2025) rule targets: AI script + TTS + generic stock clips + auto captions, template-identical structure every video. The design's own "accepted risk" says originality rests on "system-made charts and owner edits" - but charts/text cards/maps were cut from scope ("Not in this plan"). The argument the design relies on is not built.
A2. No thumbnails. For a new channel CTR is the main growth lever; only `thumbnail_text` is produced.
A3. No chapters in the description although section start times are known. No captions file (.srt) for upload; SRTs are burned in and deleted.
A4. Topic choice is "owner types a topic". No demand/outlier research. Trend watch is planned for Phase 4, but for evergreen explainers search demand and proven-topic research matters more than trends.
A5. Shorts are sections cut from the long video: no hook, may depend on earlier context, centre-cropped landscape stock, 5-word captions. Likely to underperform. 59 s cap may be outdated (Shorts can be up to 3 min since Oct 2024 - verify).
A6. Phase ordering: Phase 3 is a Cloudflare Pages+Workers+D1+R2+Access dashboard for ONE owner making ONE video/week. Very heavy build before the product has proven it can get views. GitHub-native alternatives (Releases for storage, Issues for approval/notes, built-in failure notifications) could replace most of Phase 3/4 alerts at ~zero build.
A7. Phase 2 gate ("owner watched it and judges it publishable") not passed. Risk: building infra before market test. Need a hard rubric + publish 3-5 videos and read CTR/retention before more infra.
A8. Unverified claims in the design: "YPP rises to 8,000 h / 20M views on 2027-02-01" looks like a rumour.

## B. Script / LLM

B1. Weakest model (gemini-flash-lite-latest), single shot, whole script in one JSON. Script quality drives everything. No outline->draft->critique loop. Owner has a Claude plan (option C in design) - Claude Code GitHub Action can run with a subscription OAuth token; GitHub Models is free inside Actions; other free tiers (Groq, Cerebras, OpenRouter, Mistral). Not evaluated.
B2. JSON mode without responseSchema; manual fence stripping. Structured output schema would remove parse failures.
B3. Retry on 429 with fixed 5/20/60 s waits; daily quota exhaustion is not distinguished from per-minute; retries burn quota and count as calls.
B4. A rejected script means a full regeneration. Most rejections are fixable: "quote not found" can be repaired deterministically by fuzzy-locating the quote in the source and substituting the exact span; short sections can be expanded one section at a time.
B5. Sources truncated to the first 6,000 chars per source (intros only), 3 Wikipedia search hits for the raw topic string.

## C. Research and fact-checking

C1. Wikipedia-only sources + a strict quote gate = videos that can only restate Wikipedia. This works against the playbook's angle (South Asia, producer's end) and against originality.
C2. The claim gate checks only the `claims` list. The narration itself is never checked: the model can quote one true sentence and narrate an unsupported number. Cheap deterministic check: every number/date/proper noun in narration must appear in some source (with rounding tolerance).
C3. HTML extraction via HTMLParser keeps nav/footer junk; trafilatura or similar would be cleaner.
C4. Similarity check is a no-op in the cloud (out/ is empty). The real inauthenticity risk is structural sameness, not text overlap.

## D. Visuals / footage

D1. ONE clip per section, looped with `-stream_loop -1` for ~50-60 s of narration. Pixabay clips are 10-30 s, so viewers see the same clip loop 2-5 times. Worst retention problem in the product.
D2. First search hit taken; no relevance ranking, no dedupe (handover: 8 sections used 4 clips, a crane section showed a sunset canal).
D3. No other visual types: maps/route animations (killer visual for shipping; `searoute` + Natural Earth exist), number cards, charts, Ken Burns on stills, public-domain government footage (DVIDS/NOAA/NASA), Wikimedia Commons.
D4. No fallback between Pixabay and Pexels when one returns nothing.

## E. Audio / captions / render

E1. Captions timed by character share -> drift. Kokoro emits token timestamps; could be exact.
E2. Default libass style (no outline/box/size tuning). Shorts need big centred word-level captions.
E3. No loudness normalisation (YouTube ~-14 LUFS), no music bed/ducking, no section pauses, no pronunciation lexicon (Chattogram, TEU, Panamax).
E4. Per-section encode then concat `-c copy`: AAC priming gaps/clicks at joins possible; x264 veryfast ~30 MB/min.
E5. MAX_SHORT_SECONDS duplicated in render.py and pipeline.py.

## F. Pipeline robustness / efficiency

F1. No resumability: script is not saved before voice/render; a crash after the LLM step loses the script and re-running spends quota again. No `--script` path to re-render an edited script (also needed for the Phase 3 "edit" flow).
F2. check_media fully decodes every output (slow but thorough); no duration/resolution/audio-stream assertions.

## G. GitHub Actions / ops

G1. Fixed cache key `autopilot-cache-v1` never updates (acknowledged). Use key per run + restore-keys.
G2. Artifact upload of ~250 MB per run against a private repo's free 500 MB Actions storage: two runs inside the 3-day retention may fail. Releases may be the better store.
G3. Workflow never run.

## H. Process (how the project is being built)

H1. Strong: TDD, small modules, honest docs with verified/reported tags, "shortcut:" markers, careful secrets handling.
H2. Weak: heavy planning docs relative to market validation; scope cut the very features the originality case needs; "approves every video" requires watching 7 min of video on a phone weekly - fine, but the real owner-time sink will be fixing visuals and thumbnails by hand.
