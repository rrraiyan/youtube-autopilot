# N1 - Bengali voice and text rendering (research, 2026-11-26)

Legend: VERIFIED = official page fetched or local test in this session. REPORTED = search snippet, third-party page, or recalled without a primary page (the proxy blocked learn.microsoft.com, elevenlabs.io, ai.google.dev, docs.cloud.google.com, aws, openai; only cloud.google.com/text-to-speech/pricing, huggingface.co, raw.githubusercontent.com were reachable).

## 0. Recommendation (short)
- Rendering: do NOT use ffmpeg `subtitles`/`ass` with defaults and do NOT use `drawtext` for Bengali. Both mis-shape conjuncts (tested). Use `ass=...:shaping=complex` (correct, tested) for captions, and Pillow with libraqm (raqm=True here) rendering PNG overlays for titles/lower-thirds. Fonts: Noto Sans Bengali (captions), Noto Serif Bengali or Hind Siliguri Bold (headlines).
- TTS primary: Azure bn-BD-NabanitaNeural / PradeepNeural (the only major cloud with a real Bangladesh locale; ~US$16/1M chars; word-boundary events, REPORTED for neural voices, verify on bn-BD). Fallback / premium: Gemini TTS (Flash or Flash-Lite 3.x, bn supported, ~US$0.01-0.03/min, no timestamps). Self-host option: AI4Bharat Indic Parler-TTS (Apache-2.0, GPU) - evaluate only; Bangladeshi accent unproven.
- Timing: synthesize per sentence (exact durations), then split words inside a sentence by character-weighted interpolation; if finer accuracy needed, faster-whisper (MIT) word timestamps on the generated audio. Avoid Meta MMS aligner (CC-BY-NC) and aeneas (AGPL).
- 60 s reel TTS cost: roughly US$0.01-0.03 on every cloud candidate; TTS is not the cost driver.

## 1. TTS options (commercial, bn-BD)

| Engine | Bengali / BD accent | Licence / commercial | Price | Word timings | Speed |
|---|---|---|---|---|---|
| Azure Neural bn-BD-NabanitaNeural (F), bn-BD-PradeepNeural (M) | Real bn-BD locale. Listed under bn-BD in Microsoft language-support table (REPORTED via search snippet: learn.microsoft.com/azure/ai-services/speech-service/language-support). No independent MOS comparison vs West Bengal voices found. | Commercial OK under Azure terms (REPORTED) | ~US$16/1M chars neural, 0.5M free/mo (REPORTED; pricing page rendered "$-" in search, not confirmed) | WordBoundary events in SDK; Microsoft says HD Omni supports it; for bn-BD Standard/Neural voices NOT confirmed - test | Cloud, ~real-time or faster |
| Google Cloud TTS | bn-IN only (Standard/WaveNet bn-IN-*; Chirp 3 HD bn-IN-Chirp3-HD-*; voice names differ between doc snapshots). No bn-BD in classic/Chirp3 (REPORTED). Indian accent. | Commercial OK | VERIFIED (cloud.google.com/text-to-speech/pricing): Standard/WaveNet $4/1M (4M free), Neural2 $16/1M, Studio $160/1M, Chirp 3 HD $30/1M (1M free) | SSML `<mark>` timepoints on non-Chirp voices (REPORTED); Chirp 3 HD timepoints unclear | Cloud |
| Gemini TTS (Cloud and Gemini API) | Bengali listed; docs conflict on locale code (bn-BD in Cloud Gemini-TTS list, bn-IN in Firebase page; 130+ languages) (REPORTED). Style prompts allowed, so you can ask for Bangladeshi newsreader tone. | Commercial OK (Google terms) | VERIFIED pricing page: Gemini 3.8 Flash TTS preview $9/1M audio tokens until 2026-12-31 then $18; Flash-Lite $6 then $12; 2.5 Flash-Lite Preview $10; 3.1 Flash TTS $20; input $0.50-1.00/1M text tokens; 25 audio tokens/s (REPORTED) = 1,500 tokens/min. Preview models, price rises 2027-01-01. Reported 2.5 preview retirement 2026-11-17 - check. | None (no timestamps) | Cloud |
| ElevenLabs | Bengali in Eleven v3 language list (REPORTED, 74 languages); Flash v2.5 / Multilingual v2 Bengali not confirmed. Mostly Indian-Bengali voices; BD accent via voice library/cloning. | Commercial OK on paid plans | Conflicting sources: $20-100/1M chars (REPORTED, unverified); subscription credits | with-timestamps endpoint gives character-level alignment (REPORTED, from memory) | Cloud |
| OpenAI TTS (gpt-4o-mini-tts, tts-1) | Not a documented Bengali target; quality unverified; no BD voice. | Commercial OK | Not verified (recalled ~US$0.015/min for mini-tts) | None | Cloud |
| Amazon Polly | No Bengali voices that I could confirm (searches found none). Treat as unsupported. | - | Standard $4, Neural $16, Generative $30, Long-form $100 per 1M (REPORTED) | Speech marks (word) exist for supported voices | - |
| Sarvam Bulbul v3 | Bengali among 11 Indian languages; Indian (not BD) accent | Commercial API | INR 30/10K chars (about INR 2.7 per reel; ~US$0.03) (REPORTED docs.sarvam.ai pricing); V4 Flash INR 20/10K | Not confirmed | Cloud |
| AI4Bharat Indic Parler-TTS | Bengali officially supported, emotion prompts for Bengali; named speakers (West Bengal/Indian corpora; BD accent unproven) | VERIFIED Apache-2.0 (HF model card). Check training-data terms. | Self-host; needs GPU for sane speed (~0.9B params) | None | GPU strongly preferred; CPU too slow for 60 s |
| AI4Bharat IndicF5 | Bengali supported (11 langs), voice-cloning style, needs reference audio | VERIFIED license: mit on HF (gated repo); training data licences (Rasa, IndicVoices-R) need checking | Self-host | None | GPU |
| Meta MMS-TTS ben (facebook/mms-tts-ben) | Robotic VITS, Bengali (script-based) | VERIFIED CC-BY-NC-4.0 -> NOT for commercial use | - | - | CPU fast but unusable licence |
| Coqui XTTS-v2 | No Bengali (17 languages) | VERIFIED coqui-public-model-license (non-commercial) | - | - | - |
| Kokoro-82M | VERIFIED VOICES.md: en(a,b), ja, zh, es, fr, hi, it, pt only; no Bengali. Hindi voices must not be used for Bengali text. | Apache-2.0 | - | Has token timestamps for English | - |

Quality note for Bangladeshi accent: no published listening study comparing bn-BD vs bn-IN cloud voices found. Plan a 20-sentence blind A/B with a native Bangladeshi reviewer (news headline, number-heavy sentence, brand copy) before committing. Indian-Bengali (Kolkata) voices differ in pronunciation of some consonants and vocabulary (e.g. জল/পানি, নিমন্ত্রণ) - BD portals will notice.

## 2. Word timing for Bengali captions
- Best practical (free, deterministic): per-sentence TTS calls -> exact durations -> inside a sentence split by character/grapheme weight. Karaoke accuracy ~100-200 ms; fine for reels.
- Azure WordBoundary events: use if bn-BD emits them (test).
- Whisper/faster-whisper (MIT) with word_timestamps on synthetic audio: runs on CPU (small/medium; ~1x real-time-ish on 4 vCPU for medium, REPORTED); Bengali word timing is serviceable on clean TTS audio, WER on natural speech is weaker.
- WhisperX: alignment needs a per-language wav2vec2 model; Bengali not in its default list as far as I recall (REPORTED, unverified). Could pass an IndicWav2Vec Bengali model (check licence).
- torchaudio MMS_FA / ctc-forced-aligner with MMS weights: supports Bengali via uroman romanisation, but VERIFIED (docs.pytorch.org MMS_FA) CC-BY-NC 4.0 -> not commercial.
- aeneas: AGPL-3 + espeak-ng Bengali; DTW is coarse; AGPL risk for a hosted service (REPORTED).

## 3. Text rendering - LOCAL TESTS (ffmpeg 6.1.1-3ubuntu5, built with libass, libharfbuzz, libfribidi, libfreetype, libfontconfig; Pillow raqm=True)
Test string: "বাংলাদেশের অর্থনীতি ক্ষেত্রে স্বাস্থ্য"; fonts downloaded from raw.githubusercontent.com/google/fonts (Noto Sans Bengali variable, Hind Siliguri Bold). Images in scratchpad/n1/ (all.png = comparison sheet, dt_c.png).
- subtitles/ass filter, default shaping: BROKEN (VERIFIED visually): vowel sign "ে" misordered ("বাংলাদশেরে"), visible virama in র্থ, ক্ষ and স্ব/স্থ্য unjoined.
- Same filter with `shaping=simple`: broken identically.
- `ass=file:fontsdir=fonts:shaping=complex` (HarfBuzz): CORRECT with both Noto Sans Bengali and Hind Siliguri (VERIFIED). Use this. (Default of ffmpeg's filter is not complex in this build.)
- drawtext (text_shaping default true, even with libharfbuzz built in): BROKEN (VERIFIED, same errors). Do not use drawtext for Bengali. Do not trust ffmpeg flag docs.
- Pillow: `features.check('raqm')` = True here; ImageFont.Layout.BASIC BROKEN, Layout.RAQM CORRECT (VERIFIED). Must use layout_engine=ImageFont.Layout.RAQM; Docker image needs libraqm + libharfbuzz + libfribidi (libraqm0 on Debian/Ubuntu).
- Gotchas: variable fonts load in libass but pin a static instance for bold if weights misbehave; karaoke `\k` tags that split inside a conjunct break shaping, so tag per whole word; libass line wrapping is by space so set WrapStyle and size so words don't clip; check font is found via fontsdir (fontconfig has no Bengali font by default in this container).
- Fonts (all OFL on Google Fonts; Hind OFL.txt downloaded; others REPORTED): Noto Sans Bengali, Noto Serif Bengali, Hind Siliguri, Tiro Bangla, Baloo Da 2, Anek Bangla. For news branding: Noto Serif Bengali Bold headlines + Noto Sans Bengali captions (neutral), Hind Siliguri Bold for punchy brand reels. Bundle the TTF files in the repo with OFL text.

## 4. LLM for Bengali scripts
- No current head-to-head benchmark for Claude vs Gemini on Bengali news summarisation found. Closest: arXiv 2505.05070 (Bangla consumer-health summarisation; compared GPT-4, Claude-3.5-Sonnet, Gemini-1.5-Pro; Mixtral-8x22b best on ROUGE-1/L; old models); BenLLM-Eval (LREC 2024, Claude-2 era); BANS news dataset study (Dec 2025, open models); BRAC thesis (Jan 2026) on Prothom Alo corpus + XL-Sum. Recommendation: run a 50-article internal eval (native reviewer, rubric: faithfulness, no invented numbers, idiom, length).
- Risks and mitigations: (1) numerals: emit Bengali digits ০-৯ for captions, but give the TTS spelled-out words (e.g. "বারো শ কোটি টাকা") because bn TTS number normalisation is inconsistent; keep a numeral/currency (৳, টাকা, কোটি, লাখ - lakh/crore grouping) normaliser. (2) Dates: Gregorian with Bengali month names (নভেম্বর) vs Bangla calendar (অগ্রহায়ণ); decide one house style. (3) Transliteration of names/brands (English names in Latin script break TTS and fonts): force Bengali-script spelling via a glossary; keep acronyms spelled as TTS-friendly (বিএনপি). (4) West-Bengal vs BD vocabulary (পানি/জল, গোসল/স্নান) - system prompt must say "Bangladeshi standard Bangla". (5) Length: Bengali words are longer; 60 s ~ 150-170 words/900 chars; make LLM output sentence-per-line JSON. (6) Copyright: summarise, do not copy Prothom Alo text; obtain licensing for portal content.

## 5. Concrete stack and cost per 60 s reel (~900 chars)
- TTS primary: Azure bn-BD Nabanita (female) / Pradeep (male): 900 x $16/1M = ~$0.014 (free tier covers ~550 reels/mo).
- TTS fallback/premium: Gemini 3.8 Flash(-Lite) TTS with style prompt "Bangladeshi newsreader": ~$0.009-0.014 now, $0.018-0.028 from 2027-01-01 (1,500 audio tokens + ~800 text tokens, REPORTED token ratio). Google Chirp3 HD bn-IN = $0.027. ElevenLabs ~$0.02-0.09.
- Self-host Indic Parler-TTS on a GPU: ~US$0.005-0.02 per reel on a rented GPU depending on utilisation (estimate), only if quality passes BD review.
- Alignment: sentence-level exact + interpolation (free); optional faster-whisper small/medium on CPU (compute cents).
- Rendering: ffmpeg libass `shaping=complex` for captions, Pillow+raqm PNG overlays for titles/logo bars; 4 vCPU x264 encode of 60 s 1080x1920 is ~1-3 min (estimate).
- Total external API cost per reel ~US$0.015-0.04 (TTS + LLM text), well under US$0.10.

## Sources
- https://cloud.google.com/text-to-speech/pricing (VERIFIED)
- https://huggingface.co/facebook/mms-tts-ben (VERIFIED CC-BY-NC-4.0)
- https://huggingface.co/ai4bharat/indic-parler-tts (VERIFIED Apache-2.0, Bengali)
- https://huggingface.co/ai4bharat/IndicF5 (VERIFIED MIT label, Bengali)
- https://huggingface.co/coqui/XTTS-v2 ; https://huggingface.co/hexgrad/Kokoro-82M/raw/main/VOICES.md (VERIFIED)
- https://docs.pytorch.org/audio/main/generated/torchaudio.pipelines.MMS_FA.html (REPORTED, CC-BY-NC)
- https://learn.microsoft.com/azure/ai-services/speech-service/language-support (REPORTED)
- https://docs.cloud.google.com/text-to-speech/docs/chirp3-hd ; https://docs.cloud.google.com/text-to-speech/docs/gemini-tts ; https://firebase.google.com/docs/ai-logic/generate-speech (REPORTED)
- https://elevenlabs.io/docs/help-center/other/what-languages-do-you-support (REPORTED)
- https://docs.sarvam.ai/api/pricing (REPORTED)
- https://arxiv.org/abs/2505.05070 ; https://aclanthology.org/2024.lrec-main.201 ; https://www.preprints.org/manuscript/202512.2210 (REPORTED)
- Local tests: /tmp/claude-0/-home-user-youtube-autopilot/6435c6aa-3455-562e-bfaf-34db6b18c7c6/scratchpad/n1/ (all.png, dt_c.png, *.ass)
