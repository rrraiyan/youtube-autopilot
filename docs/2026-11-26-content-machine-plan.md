# Content machine plan (draft for review, 26 November 2026)

Goal: turn the YouTube explainer pipeline into one engine that makes three kinds of content at $0 running cost, with every shot a relevant moving picture (never a text card), an expressive voice, and topics picked from what people are talking about now.

## Products (the scope)

| Product | Output | Built from |
|---|---|---|
| **Explainer** | One 16:9 full video plus 3-5 standalone 9:16 reels. Each reel has its own hook in the first 2 s, one open question, the payoff, and a cliffhanger into the next part or the full video. | The current pipeline: sourced research, fact checks, stock + archive pictures, AI pictures to fill gaps |
| **Story series** | Animated episodes (45-90 s reels) with recurring characters, like the reference reel: hook, twist, two-choice cliffhanger. Part 2 follows the most-commented choice. A long cut stitches episodes. | Series bible (characters, setting, tone) + AI stills of the same characters + camera motion, parallax and effects + two-voice drama narration |
| **Brand content** | Ad and campaign reels in 2-3 hook variants for A/B tests, plus a 16:9 cut. | A brand kit folder (name, colours, fonts, logo, product photos, voice, claims allowed) + motion graphics + stock/AI scenes |

## Limits (stated before building)

- **No true character animation at $0.** Story episodes are AI stills with camera moves, depth parallax, light and particle overlays, cuts on the beat. Characters do not walk or lip-sync. Real AI video exists (Cloudflare LTX-2.3 Fast, 9:16 supported, $0.03/s at 720p, about $0.18 per 6 s clip) and is built as an off-by-default option.
- **Social listening uses official APIs and public feeds only.** Instagram, TikTok and X trends are not available free or within their terms (TikTok Research API is academic only; Instagram hashtag search needs app review and allows 30 tags a week; scraping breaks terms). Reddit's terms could not be checked, so it is left out.
- **Gemini voice quota is unknown.** The free tier works (tested today: gemini-3.8-flash-tts, 3.1-flash-tts-preview, 2.5-flash-preview-tts all returned audio). Google publishes no daily cap for TTS; one forum report says 10 requests/day. So each script is voiced in one or two calls, and Kokoro takes over automatically when the quota runs out. Free-tier inputs may be read by Google reviewers.
- **No auto-posting in this build.** Packages are exported for hand-posting first (measure hooks before automating). Instagram/Facebook API posting needs a Meta app and review by the owner.
- **Monetisation risk stays.** YouTube does not pay for "AI-generated content made with generic or unoriginal templates giving the impression of mass production" (support.google.com/youtube/answer/1311392). Meta demotes unoriginal content. Mitigation: original scripts and story arcs, varied visual templates, AI disclosure on. Facebook monetisation eligibility for Bangladesh was not verified.

## Checked facts the plan rests on

- Cloudflare FLUX.2 klein 4B (`@cf/black-forest-labs/flux-2-klein-4b`), multipart form, `input_image_0` reference: tested today, 768x1344, ~13 s, the same mannequin character kept its coat, cap and build in a new scene. Poses follow the prompt loosely. Free within 10,000 neurons/day (exact neurons per image not measured; the price list suggests about 100-130).
- Gemini image models have no free API tier. Hugging Face, Kaggle and Colab free GPU are too limited or unclear for automation. Modal gives $30/month credit (fallback for later).
- Depth-Anything-V2-Small is Apache-2.0 (larger sizes are non-commercial). DepthFlow is AGPL, so we write our own warp.
- faster-whisper gives word timestamps on CPU (MIT). FFmpeg burns ASS karaoke captions.
- Image sources with free APIs and commercial use: Pexels photos+video (key, 200/h), Pixabay images (have key), Openverse (CC, per-item licence), The Met (CC0, no key), Art Institute of Chicago (CC0), Smithsonian (CC0, api.data.gov key), NYPL (public domain items). Out: Flickr API (non-commercial), Unsplash (requires hotlinking).
- Listening sources: YouTube Data API (mostPopular by region 1 unit, search 100 calls/day, comments 1 unit), Google Trends RSS `trends.google.com/trending/rss?geo=BD`, Google News RSS, Wikipedia pageviews, HN Algolia, GDELT DOC 2.0 (TimelineVol), Mastodon trends, Lemmy.

## Build, in order (revised after the Opus review; each step tested, then hand-posted and logged in the ledger)

0. **Measure now.** Hand-post the existing Shorts. In parallel, hand-make one 45-60 s story pilot (about 20 FLUX.2 klein stills of two characters, one original look aimed at adults, existing camera moves, one Gemini TTS call) and judge it before any story code.
P. **Profiles as the base (owner's decision, 26 Nov).** Every output belongs to a profile, a channel or a brand: `profiles/<name>/` holds `profile.toml` (kind, audience, regions, voice and its style direction, AI picture style, colours, fonts, logo, pacing), `playbook.md` (the rules the writer follows), optional `examples/`, and `lessons.md`, which grows as the owner teaches it. Writer, editor and scorer read all of it. A new channel or brand is a new folder, not new code; nothing global, so the structure can later serve many customers (a SaaS). Brand mode is built on this, not deferred.
1. **Never a card.** Picture chain per shot: search the new sources, keep only items whose own licence field allows commercial use (Openverse, museums and NYPL are mixed), score preview images with CLIP/SigLIP on CPU before downloading anything, threshold calibrated on about 50 shots hand-labelled good/bad from the three test videos; then a FLUX still; then reuse the best earlier visual with a different move. A card only if all fail, reported as an issue. Pexels searched in portrait for reels (`footage.py:21` hard-codes landscape). Title, hook and end cards become text over moving pictures.
2. **Voice and timing together.** Voice by paragraph with Gemini TTS (style direction per product); faster-whisper word times matched to the script's words (difflib) rebuild the per-sentence timings that `timeline` needs (`pipeline.py:305-327`) and flag skipped or repeated words; one voice per video (any Gemini failure re-voices the whole video with Kokoro, logged); final `loudnorm` pass; music bed from a local folder of hand-downloaded Pixabay tracks with ducking, each track's source recorded. Karaoke captions come from the same word times.
3. **Reels-first writer.** Standalone reel scripts (hook, open loop, payoff, cliffhanger), 2-3 hook variants; per-product shot length (reels 2-3 s) and AI-image budget instead of the fixed 4-8 s and 30-image cap (`timeline.py:15`, `__main__.py:74`); all pictures checked to exist before voicing and rendering. Small YouTube title mining for hook patterns goes in here, plus a free hook check (under about 12 words, opens a question) and a human 1-5 hook score in the ledger.
4. **Motion.** Depth parallax (Depth-Anything-V2-Small, own warp), camera moves by shot type, cut transitions, light/dust overlays from Pixabay video. Render time measured on the laptop and on a GitHub runner.
5. **Story series mode, only if the pilot scored well.** Series bible with character references; episode writer (hook, twist, two-choice cliffhanger, both part-2 outlines); story path that allows people in AI stills (today `_ai_ok` refuses person words, `pipeline.py:113-119`); AI cache key includes model, reference-image hash and seed (today it is the prompt only, `aiimage.py:25-26`); Kokoro for the second voice to save Gemini quota; votes counted by hand at first.
6. **Listening, small.** YouTube mostPopular, Google Trends RSS and Wikipedia pageviews for the owner's chosen audience countries; more sources only if these prove useful.
7. **QC, if the ledger still shows bad pictures.** Gemini pass/fail on sampled frames; a defect re-rolls that shot once.
8. **Brand mode, when a real brand brief exists.** Brand kit folder, hook variants, brand colours and fonts. Real brand material stays off the Gemini free tier, whose inputs Google may read.

**Owner decisions, 26 Nov (later):**
- Voice: `gemini-3.8-flash-tts` with inline style tags (e.g. `[low, tense, slow]`, tested: tags are not read aloud), then `gemini-3.1-flash-tts-preview`, then Kokoro. A spoken "Say in ...:" prefix is read aloud by 3.8; a system instruction is rejected by it.
- Story pilot (`test-videos/story-pilot/episode1.mp4`): story, background and narration good; animation too basic and inconsistent (character size changes, keeper standing on a table, stray mannequins). Main character and main animations need more detail and real motion.
- Keys now in `.env`: Groq, Coverr (stock video API), YouTube Data API. Pexels no longer issues API keys, so it stays off.
- Design: "slots" (from the side chat): writer, voice, picture, video-generator and so on, each with a free default and an ordered list of providers; a paid key added to `.env` takes over the shots that provider does best, with automatic fallback. Nothing is paid until a key exists.
- Story mode route (owner's choice): layered 2.5D animation (characters cut out of each still and animated over the background: sway, step, turn, parallax) plus an AI check that rejects off-model stills; and real AI video for 3-5 hero shots per episode on Modal's $30/month free credit with an open image-to-video model (Wan 2.2, Apache). Modal timing and cost per clip not verified yet; the owner creates the Modal account.
- Character look: detailed carved and painted 3D figurines (visible joints, wood grain, small expressive eyes or marks, fixed outfits and props), close to the reference reel but more detailed.

- Cloud (owner's decision): the engine runs on Modal, CPU only for now (tested: no card needed for CPU, 20 cores, FFmpeg via apt; $0.0000131 per core-second; up to 100 containers at once). Word timing via Groq's Whisper API (word timestamps supported; free-tier limits not published). Phase 1: `cloud/modal_app.py` runs the whole CLI in a container with cached downloads and models. Phase 2: sections rendered in parallel containers. GPU video skipped for now: Modal blocks GPU until a card is added.

Cut: the paid LTX video option (contradicts "no paid AI for now").

Not checked yet: Gemini TTS audio length per call; FLUX.2 klein output licence through Cloudflare; Pixabay music and YouTube copyright claims; Facebook monetisation for Bangladesh.

Implementation: Sonnet implementer agents, one step at a time (most steps touch `pipeline.py`), each with tests; Opus reviews each finished step.

## What the owner provides

Free Pexels API key; optional free api.data.gov key (Smithsonian); free YouTube Data API key for listening; 5-10 music tracks downloaded by hand from Pixabay Music (no API); brand assets for brand mode.
