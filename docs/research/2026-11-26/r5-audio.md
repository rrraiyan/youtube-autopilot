# R5: voice, audio, captions, encoding (assessment of youtube-autopilot, 2026-11-26)

Evidence tags: VERIFIED = read in source or reproduced locally by me; REPORTED = third-party claim or my background knowledge that I could not open at the primary source (support.google.com was blocked by the session network; it needs allow-listing to verify YouTube's own pages).
Local test dir: /tmp/claude-0/-home-user-youtube-autopilot/6435c6aa-3455-562e-bfaf-34db6b18c7c6/scratchpad/r5/t (ffmpeg 6.1.1 synthetic tests). Fetched sources: .../r5/src.

## 0. Repo facts (VERIFIED, read)
- voice.py: `KPipeline(lang_code="a")`, loop `for _, _, audio in pipeline(text, voice="af_heart")`, discards the Result object (so no tokens), writes 24 kHz mono PCM_16 WAV.
- render.py: `captions_srt` splits by character share (even `seconds * done/total`), `subtitles=` default style (libass default: Arial 16 on 384x288 PlayRes, scaled), per-section `libx264 -preset veryfast -c:a aac` with NO `-crf`/`-b:a`/`-ar` (so x264 CRF 23 default, AAC at 24 kHz source rate, default ~128 kbps mono-ish), then `concat -c copy`.
- Workflow (.github/workflows/make-video.yml) installs `ffmpeg espeak-ng`, so Misaki's espeak fallback is active for out-of-dictionary words.

## 1. Kokoro word timestamps
VERIFIED (source, hexgrad/kokoro main `kokoro/pipeline.py`, pyproject version 0.9.4, PyPI latest kokoro 0.9.4 uploaded 2025-04-05; misaki 0.9.4 same date; no newer release as of today):
- https://raw.githubusercontent.com/hexgrad/kokoro/main/kokoro/pipeline.py
- `KPipeline.__call__` yields `KPipeline.Result(graphemes, phonemes, tokens, output, text_index)`. It is a dataclass with `__iter__` returning `(graphemes, phonemes, audio)` for backwards compat, which is why the repo's 3-tuple unpacking works. Use `for r in pipeline(...)` and read `r.tokens` and `r.audio`.
- For English (`lang_code` in 'ab'), `join_timestamps(tks, output.pred_dur)` is called per chunk and sets `MToken.start_ts` / `end_ts` (seconds, floats) from the duration predictor (`pred_dur / 80 * 2`, i.e. frames of 1/40 s). `MToken` (misaki/token.py) has `text, tag, whitespace, phonemes, start_ts, end_ts`.
- Caveats VERIFIED in code: (a) timestamps are relative to the START OF EACH Result chunk (chunks split at newline per `split_pattern=r'\n+'` and at 510 phoneme tokens), so you must add the running sum of preceding `len(audio)/24000`; (b) they are model-predicted durations, not forced alignment, but they are the durations the vocoder actually uses so they match the audio to within ~tens of ms (REPORTED, I could not run torch); (c) tokens without phonemes (some whitespace/punctuation) are skipped and can leave `start_ts=None`; (d) with `speed != 1` durations are already scaled; (e) only English and the other `en_tokenize` path populate tokens; non-English chunking path does not.
- Minimal code:
```python
t0 = 0.0; words = []
for r in pipeline(text, voice="af_heart", split_pattern=r"\n+"):
    a = r.audio.detach().cpu().numpy()
    for tk in r.tokens or []:
        if tk.start_ts is not None and tk.text.strip() and tk.end_ts is not None:
            words.append((tk.text, t0 + tk.start_ts, t0 + tk.end_ts))
    t0 += len(a) / 24000
```
- Consequence: captions and word-highlight can be generated for free, zero extra compute, replacing the char-share SRT. Group words into cues at sentence/clause punctuation, 32-42 chars per line max, 2 lines, min cue 1 s, and start each cue at first word start_ts and end at last word end_ts (plus ~100 ms hold).

Alternatives for word timing (REPORTED; not needed if Kokoro tokens are used):
- stable-ts (`model.align(audio, text, language='en')`, v2.19.1 per https://pypi.org/project/stable-ts/): forced alignment of KNOWN text with Whisper cross-attention + DTW; docs say align is "significantly faster" than transcribing; `dq=True` dynamic quantisation option for CPU. Pip pulls torch + openai-whisper; `tiny.en`/`base.en` is enough for clean TTS audio. No official CPU RTF published; rule of thumb (REPORTED/estimate) base.en align on 4 vCPU runs several times faster than real time, so ~10-30 s per 5 min of audio. Must be measured.
- WhisperX (https://github.com/m-bain/whisperx): wav2vec2 phoneme forced alignment; accurate, but README speed figures are GPU; CPU int8 supported; heavier install (pyannote/VAD) than needed.
- whisper-timestamped (https://github.com/linto-ai/whisper-timestamped): DTW on cross-attention; transcribes rather than aligning; slower than stable-ts align.
- aeneas: espeak-based DTW; old, numpy/python-version friction; lower accuracy; not recommended.
- ctc-forced-aligner / torchaudio `forced_align` with MMS_FA: lightweight alternative if torch already present.
Verdict: use Kokoro's own `start_ts`/`end_ts`; keep stable-ts align as a fallback only if audio is post-processed (time-stretched) or a different TTS is adopted.

## 2. Pronunciation control (VERIFIED in misaki source and README)
Sources: https://github.com/hexgrad/misaki (README), `misaki/en.py`, https://raw.githubusercontent.com/hexgrad/kokoro/main/kokoro/pipeline.py
1. Inline markdown override: `[Chattogram](/tʃˈætəɡɹæm/)`. `G2P.preprocess` matches `\[([^\]]+)\]\(([^\)]*)\)`; a value of the form `/.../` sets that token's phonemes directly (rating 5, highest). Other link values: `[word](+1)`/`(-1)`/`(0.5)` stress up/down, `[word](#...#)` number flags. This is used in the README itself: `[Kokoro](/kˈOkəɹO/)`. The phoneme alphabet is Misaki's (not IPA exactly): US English uses `A I O W Y` for diphthongs eɪ aɪ oʊ aʊ ɔɪ, `ʤ ʧ` for affricates, `ɾ` flap, `ˈ ˌ` stress; must be characters in the Kokoro vocab (assert in Lexicon). Reference table: https://github.com/hexgrad/misaki/blob/main/EN_PHONES.md (listed in README; I did not open it; tell the implementer to).
2. Programmatic lexicon, no markup in narration: `pipeline.g2p.lexicon.golds['chattogram'] = 'tʃˈætəɡɹæm'` (golds is a plain dict, keys lowercase; values str or dict keyed by POS tag with a 'DEFAULT'). Inspect: `pipeline.g2p.lexicon.golds`, `.silvers`. Best place to keep a `pronunciations.json` loaded at KokoroVoice init. Hedge: this is a public attribute used by the lookup path (`self.golds.get(word)` in `Lexicon.lookup`) but not documented as API; verify after any misaki upgrade (misaki 0.9.4 is the pinned latest).
3. Pre-substitution on text: spell out in respelling the model handles, e.g. "Chattogram" -> "Chittagong" (the common English form, probably in dictionary or at least regular for espeak), "TEUs" -> "T E Us" or "twenty-foot equivalent units", "Panamax" -> `[Panamax](/pˈænəmˌæks/)`, "Malacca" -> `[Malacca](/məlˈækə/)`. Digits/currency: Misaki handles numbers; check "$1.2bn", "2.5%" etc.
4. How OOV words behave (VERIFIED): `KPipeline.__init__` sets `en.G2P(fallback=espeak.EspeakFallback(...), unk='')`. If espeak-ng is missing the words are SILENTLY DROPPED ("OOD words will be skipped" warning). The workflow does install espeak-ng, good, but local dev boxes without it will drop words; add a startup check that fails loudly. All-caps unknown words (TEU) go through `get_NNP`, which spells letters: probably "T-E-U", acceptable for TEU; plural "TEUs" is the risky one, test it.
5. Practical: build a 20-30 word `pronunciations.json` for the topic domain (ports, ship classes, Malacca, Hormuz, Suez, Rotterdam, Chattogram, Panamax, Neopanamax, Ro-Ro, bunker, IMO), generate each once, and listen. Cheap, high impact for credibility.
6. Pauses/prosody: Kokoro reads punctuation; commas/ellipses/em-dashes give short pauses, a blank line (`\n`) splits into separate Results with NO inserted silence, so add silence yourself (section 4).

## 3. Is Kokoro still the best free CPU narration voice? (late 2026)
Search evidence is mostly vendor blogs (REPORTED, low quality): https://ocdevel.com/blog/20250720-tts, https://micdrop.dev/blog/top-open-source-text-to-speech-models, https://www.scriptbyai.com/best-open-source-tts-models/, https://localaimaster.com/blog/best-local-tts-models.
Licences (VERIFIED via HF API, huggingface.co/api/models/<id>, accessed today):
| Model | Weights licence | Commercial use | Last HF update | CPU practicality |
|---|---|---|---|---|
| Kokoro-82M (hexgrad) | Apache-2.0 | yes | 2025-04-10 | good: community bench RTF 0.47 on 4 vCPU EPYC PyTorch (REPORTED, https://raw.githubusercontent.com/gauravvij/kokoro-tts-vs-supertonic-3-tts/main/results/benchmark_report.md), another report 0.66 (REPORTED, https://ocdevel.com/blog/20260711-quantized-cpu-tts) => roughly 28-40 s compute per audio-minute |
| Chatterbox (Resemble) | MIT | yes (watermarked output, PerTh) | 2026-06-10 | 0.5B Llama backbone; GPU-oriented; "Nano" 110M CPU variant mentioned (REPORTED); CPU long-form much slower than Kokoro; voice cloning is the draw |
| F5-TTS (SWivid) | CC-BY-NC-4.0 | NO (non-commercial weights) | 2025-03-21 | excluded for a monetised channel |
| Orpheus 3B (canopylabs) | Apache-2.0 | yes | 2025-05-06 | 3B Llama: not CPU-feasible in free runner time |
| Dia 1.6B (nari-labs) | Apache-2.0 | yes | 2025-06-01 | dialogue model, GPU; not for single-narrator CPU |
| VibeVoice 1.5B (Microsoft) | MIT on HF card but earlier README flagged research-only use; check current README | uncertain | 2026-01-22 | 1.5B, multi-speaker podcasts, no CPU benchmark found |
| Kitten TTS nano 0.8 (15M) | Apache-2.0 (REPORTED, https://github.com/KittenML/KittenTTS); KittenTTS 2 reportedly has a $1M revenue cap licence (REPORTED, betterstack) | v0.8 yes | n/a | very fast, 25-56 MB, but ranked below Kokoro on naturalness (REPORTED, https://voicechanger.live/text-to-speech/compare/kokoro-vs-kitten-tts) |
| Piper | engine GPL-3.0 (piper1-gpl), per-voice licences vary, rhasspy/piper-voices tagged MIT on HF | check each voice | 2026-11-24 | fastest (32x RTF on Mac, REPORTED https://5uck1ess.github.io/tts-bench/mac-default/speed.html) but flatter, robotic for long-form |
Conclusion (judgement, not verified by listening): no model I found beats Kokoro on the joint criterion "Apache/MIT + runs at ~2x realtime on 2-4 CPU cores + stable over multi-minute reads". Chatterbox may sound more expressive but costs 10x+ compute on CPU; revisit only if a GPU or paid tier appears. Kokoro weights have not been updated since April 2025, so the quality ceiling is fixed; improvement must come from text prep, pronunciation lexicon, speed (try 0.95-1.0), voice blending (`"af_heart,af_bella"` averages packs: VERIFIED in `load_voice`), and post-processing.
Tip: Kokoro tends to rush long sentences; keep sentences under ~25 words, one newline per sentence so each is its own Result, which also gives natural sentence-boundary silence control.

## 4. Loudness, music, silences
### YouTube target
- REPORTED (third-party; official support.google.com page unreachable): YouTube normalises playback toward about -14 LUFS integrated; louder content is turned DOWN, quieter content is generally NOT boosted. Sources: https://forum.shotcut.org/t/ideal-volume-levels-for-audio-on-youtube-uploads/12293/13, https://youtubedownload.minitool.com/news/youtube-loudness-standard.html, https://workflow.frame.io/guide/loudness-for-youtube, https://productionadvice.co.uk/youtube-loudness/. Peaks: keep true peak <= -1 dBTP (-1.5 for AAC headroom).
- Kokoro output is unnormalised and typically quiet; my synthetic test went from -32.5 LUFS raw. A quiet video sounds weak next to others because YouTube will not raise it. So normalise to -14 LUFS (voice-only explainers: -14 to -16 is fine; -14 keeps parity).
### ffmpeg two-pass (VERIFIED locally on ffmpeg 6.1.1; synthetic pink-noise test, -32.6 LUFS in, -14.6 LUFS out, TP -1.5)
Run it ONCE on the whole concatenated narration (voice + silences, BEFORE adding music), never per section, otherwise each section is levelled independently and loudness jumps between sections.
```bash
# pass 1: measure
ffmpeg -nostdin -i narration.wav -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p' > m.json
# pass 2: apply linear (no dynamic pumping). jq/python fills the measured_* values
ffmpeg -y -i narration.wav -af "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=$I:measured_TP=$TP:measured_LRA=$LRA:measured_thresh=$TH:offset=$OFF:linear=true,aresample=48000" -c:a pcm_s16le narration_n.wav
```
Notes: `linear=true` only works when the measured values are supplied and the required gain fits within the TP limit, otherwise ffmpeg silently falls back to dynamic mode (check `normalization_type` in the JSON; mine printed "dynamic" for pass 1, which is the expected pass-1 report). Always output at 48 kHz (loudnorm upsamples internally to 192 kHz). Alternative single-pass: `-af "acompressor=threshold=-18dB:ratio=3:attack=10:release=200,loudnorm=I=-14:TP=-1.5"`; or `pyloudnorm` + `alimiter`. Verify result with `ffmpeg -i out.mp4 -af ebur128=peak=true -f null -`.
### Silences between sections
Pad on the audio side before the single encode (no cost):
```bash
# 0.6 s of silence after each section, 0.35 s inside a topic; sections as WAV
ffmpeg -f lavfi -i anullsrc=r=24000:cl=mono -t 0.6 -c:a pcm_s16le gap.wav
# or per section: -af "apad=pad_dur=0.6"  (apad pads the end; add adelay=300 for lead-in)
```
Better, do it in Python when concatenating arrays: `np.zeros(int(0.6*24000))`. Add 0.4-0.8 s between sections and 0.25 s at the very start; 1.0 s tail for the outro. Extend the video clip duration by the same amount (render uses `-t seconds`, so use the padded length).
### Background music
Licence-safe sources (YouTube: monetisation allowed for Audio Library tracks per YouTube's own help page, result snippet https://support.google.com/youtube/answer/3376882):
- YouTube Audio Library (Studio): standard licence tracks need no credit; filter "Attribution not required"; Creative Commons-tagged tracks require pasting the attribution text into the description (VERIFIED in the YouTube help snippet above). Safest because Content ID will not claim your own use. No official API for bulk fetch; download is manual in Studio, so not scriptable. Pick 5-10 tracks once, commit them to the repo (check the file size), rotate.
- Pixabay Music: licence allows monetised YouTube use, but tracks may still carry Content ID registrations by some uploaders and Pixabay itself says claims can occur and can be resolved by showing the licence (REPORTED: https://pixabay.com/ko/blog/posts/intellectual-property-explained-441/, https://hellothematic.com/thematic-vs-pixabay/). Risk is a claim that diverts revenue until disputed; acceptable for a hands-off pipeline only if you pre-vet tracks.
- Incompetech (Kevin MacLeod): CC-BY 4.0 needs credit line in description; I did not retrieve its licence page (REPORTED from background knowledge; verify at incompetech.com/music/royalty-free/licenses). Many of his tracks ARE in Content ID via third parties; widely known source of claims on the web (REPORTED).
- Free Music Archive: per-track CC licences; filter for CC-BY / CC0 only, avoid NC and ND; Content ID risk similar (not verified).
Recommendation: manually curate 5-8 instrumental ambient loops from the YouTube Audio Library, keep a `music/ATTRIBUTION.md` and append the credit line to the description automatically.
### Ducking recipe (VERIFIED locally, ffmpeg 6.1.1 has sidechaincompress, alimiter, amix; test result -13.6 LUFS final with music on tone)
```bash
ffmpeg -y -i narration_n.wav -stream_loop -1 -i music.wav -t "$DUR" -filter_complex \
 "[1:a]volume=0.20,aformat=channel_layouts=stereo,afade=t=in:d=2,afade=t=out:st=$((DUR-3)):d=3[m];
  [0:a]aformat=channel_layouts=stereo,asplit=2[v][sc];
  [m][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400:makeup=1[duck];
  [v][duck]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.89[out]" -map "[out]" mix.wav
```
Music bed about -28 to -30 LUFS relative to the -14 LUFS voice (volume 0.12-0.20 for a typical track), ducks a further ~10 dB while voice is present. Run loudnorm AFTER the mix if the music is loud, or normalise narration first and keep music well under it (my test: -14.6 voice LUFS -> -13.6 after mix, so re-measure and trim if needed). `stream_loop` on the audio input works with `-stream_loop -1` before `-i`.

## 5. Captions
### Long-form: burn-in vs uploaded SRT
- Recommendation (judgement + REPORTED YouTube behaviour): upload the SRT/VTT via the Data API as the primary, searchable/translatable/accessibility caption track (`captions.insert`, 400 quota units; needs OAuth scope youtube.force-ssl, check quota), and do NOT burn in for long-form. Reasons: viewer-toggleable, indexed text, no re-encode cost, auto-translate. Burned-in text cannot be turned off, collides with on-screen lower thirds, and gets blurry at 360p-480p. Burn-in only where captions are the design (Shorts, muted autoplay). If keeping burn-in on long-form for visual consistency, ALSO upload the SRT, but then viewers who enable CC see duplicates; so choose one. I could not verify YouTube API quota numbers (support.google.com / developers.google.com were not opened).
### Styled ASS for burn-in (VERIFIED renders in local libass; image rendered at 1920x1080)
Use `ass=file.ass` (set PlayResX/Y to the video size to make font sizes px-accurate) and `ScaledBorderAndShadow: yes`.
```
[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Long,DejaVu Sans,54,&H00FFFFFF,&H000000FF,&H00000000,&H99000000,1,0,0,0,100,100,0,0,3,2,0,2,240,240,108,1
Style: Short,DejaVu Sans,84,&H0000FFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,6,2,5,80,80,520,1
```
- Long: BorderStyle 3 = opaque box (BackColour &H99 = ~40% transparent black), 54 px at 1080p, MarginV 108 (10% bottom), MarginL/R 240 (title/action safe about 12.5%), max 2 lines x ~42 chars. Bold white on dark box is readable on any footage.
- Shorts (9:16 1080x1920): Alignment 5 (middle) or lower-third at MarginV ~ 480-520 to stay clear of YouTube's bottom UI (title/channel/Like column, roughly the bottom 20-25% and right 15%); 2-4 words per event, 80-90 px, BorderStyle 1 outline 6 + shadow 2.
- Fonts: GitHub ubuntu runners have DejaVu; if you want Inter/Montserrat, vendor the TTF in `fonts/` and use `ass=file.ass:fontsdir=fonts`. The current drawtext FONT_CANDIDATES hack can be replaced by the same file.
### Word-by-word highlight for Shorts (from Kokoro word times)
Approach 1: karaoke tags. Caveat VERIFIED in my render: in libass, `\kf` sweeps from SecondaryColour (not yet sung) to PrimaryColour (sung), so set Primary = highlight (yellow) and Secondary = white, as in the Short style above (my first test had them reversed and highlighted the wrong side). Text: `{\kf45}Chattogram {\kf32}handles ...` where the number is centiseconds of each word, including the trailing gap.
Approach 2 (more robust, pop style): one Dialogue event per word with the whole 3-5-word line visible and the active word coloured/scaled: `Dialogue: 0,start_w,end_w,Short,,0,0,0,,Container {\c&H00FFFF&\fscx115\fscy115}ships{\r} carry most`. Events can touch (end_w = next start) with no flicker.
Generation: group words (from section 1) into lines of <=4 words or break at punctuation, emit events; trivial 40-line Python, no extra dependencies, no extra compute.

## 6. Concat of separately encoded AAC segments with `-c copy`
Test (VERIFIED, ffmpeg 6.1.1, 8 synthetic sections of 7.04-7.30 s, 24 kHz sine WAVs, each encoded with `libx264 veryfast -c:a aac`, same params as render.py, then `-f concat -c copy`):
- Total source audio 57.336 s. Copy-concat result: audio stream 57.411 s (+75 ms), video 57.371 s starting at 0.042 s. Cumulative +9 ms per join, drift small in container terms (about 0.13 percent).
- Decoded timeline: each join inserted 0-43 ms of digital silence (silencedetect: 42.7, 42.6, 42.5, ~0, 0.6, 14.5, 30.7, 7.0 ms), i.e. up to one AAC frame (1024 samples = 42.7 ms at 24 kHz). It comes from AAC encoder priming/padding at each segment boundary that `-c copy` preserves rather than trims. With 48 kHz AAC the gap halves (0-25 ms). My tone-boundary measurement also placed later boundaries up to ~0.4 s late versus the ideal timeline in the 24 kHz case; I consider that figure less reliable (zero-crossing detector on resampled audio) and report only the silencedetect numbers as firm.
- Practical effect for narration: sections end and begin with near-silence, so the 0-43 ms gaps mostly land in pauses; audible clicks are unlikely but possible if a section ends mid-phoneme or music is added; there is no cumulative A/V desync worth hearing on a 10-minute video, but the video track and audio track durations disagree slightly per segment (video 7.033 s vs audio 7.037 s in section 1), which concat copy resolves by shifting subsequent timestamps. Players can show lip-sync drift only for on-screen speakers, which this channel does not have.
- Other risk: any section whose encode parameters differ (resolution, fps, sample rate, SPS) breaks `-c copy`; and `-c copy` with `-stream_loop` clips plus `-t` works only because each part is independently valid.
- Alternatives:
  - B (recommended): concat the WAVs first (Python `np.concatenate` with explicit silences), normalise/mix once, then encode audio ONCE. Test result: video 57.333 s / audio 57.335 s; tone boundaries within +/-7 ms of ideal; no silent gaps. B also lets loudnorm and music work over the whole narration, and gives exact absolute word timestamps for captions (cumulative offsets are known by construction).
  - C (concat filter, re-encode everything): 57.433 v / 57.441 a in my test; correct but re-encodes video again (slow) and offers no accuracy over B.
  - For the video, either keep per-section clip encodes and concat video-only with `-c copy` (video segments are ok to copy when params are identical and each starts on an IDR keyframe; x264 does this), then mux with the single audio track: `ffmpeg -f concat -safe 0 -i v.txt -i full.m4a -map 0:v -map 1:a -c copy -movflags +faststart out.mp4`. Or build one filtergraph with all clips and one encode.
```bash
# audio: one file
ffmpeg -y -i narration_n.wav -ar 48000 -c:a aac -b:a 192k full.m4a
# video segments: encode WITHOUT audio, identical params, forced keyframe at segment start
ffmpeg ... -an -c:v libx264 -preset veryfast -crf 21 -r 30 -g 60 -keyint_min 60 seg$i.mp4
ffmpeg -y -f concat -safe 0 -i v.txt -i full.m4a -map 0:v -map 1:a -c copy -movflags +faststart -shortest final.mp4
```
Check each segment video duration is exactly N/30 s (use `-frames:v` rather than `-t` to avoid ±1 frame errors) so the sum equals the audio length; truncate with `-shortest` or pad last frame with `tpad`.

## 7. Encoding for YouTube
REPORTED (YouTube's page https://support.google.com/youtube/answer/1722171 could not be opened; the following is from search snippets + background knowledge): MP4, H.264 High profile, progressive, closed GOP, GOP <= half the frame rate (about 0.5 s... YouTube's page says "GOP of half the frame rate"; the live page says 2 s), 2 consecutive B-frames, CABAC, yuv420p, `+faststart` (moov at start); audio AAC-LC 48 kHz stereo (recommended 384 kbps for stereo, 128 kbps mono is acceptable; speech needs less) ; SDR 1080p30 recommended upload bitrate ~8 Mbps (the live table I could not read; VOD table in YouTube help says 8 Mbps for 1080p 24-30fps). YouTube re-encodes everything, so there is no benefit to uploading above that.
VERIFIED local timing (this machine 4 cores, ffmpeg 6.1.1; synthetic content; scale to GitHub runners accordingly: public repos get 4 vCPU, private free get 2 vCPU, REPORTED):
| Content (1080p30) | preset / crf | encode time | size |
|---|---|---|---|
| flat card + ASS, 30 s | veryfast/23 | 5.2 s | 0.31 MB |
| same | veryfast/20 | 5.8 s | 0.35 MB |
| same | medium/20 | 7.0 s | 0.36 MB |
| testsrc2 (busy, 10 s) | veryfast/23 | 4.1 s | 6.7 MB (~40 MB/min) |
| same | veryfast/20 | 4.3 s | 9.0 MB |
| same | medium/20 | 10.2 s | 10.2 MB |
Interpretation: busy footage at veryfast CRF 23 gives ~40 MB/min here, comparable to the repo's ~30 MB/min, i.e. about 4-5 Mbps, already under YouTube's ~8 Mbps recommended. Quality is the issue only for fine detail (text, charts). Proposed settings:
```bash
-c:v libx264 -preset veryfast -crf 20 -maxrate 10M -bufsize 20M -profile:v high -pix_fmt yuv420p \
-r 30 -g 60 -keyint_min 60 -sc_threshold 0 -bf 2 -movflags +faststart \
-c:a aac -b:a 192k -ar 48000 -ac 2   # or -ac 1 -b:a 128k for mono narration
```
- CRF 20 + maxrate cap keeps size under about 10 Mbps and file size manageable for the 256 GB/day upload limits (irrelevant) and for the runner's artifact storage. `-g 60 -sc_threshold 0` gives a keyframe every 2 s (safe for YouTube; closed GOP default for x264 with `-x264-params open-gop=0` is the default when keyint set). `veryfast` vs `medium`: medium doubles encode time (10.2 vs 4.1 s per 10 s busy video) for ~5 percent bitrate saving, not worth it on free runners; `fast` is a fair compromise. Add `-tune stillimage` only for static cards.
- Pre-scale stock clips once: `scale=1920:1080:force_original_aspect_ratio=increase,crop` is already done; do `fps=30` before subtitles (already). Putting `subtitles/ass` after scale keeps burn-in crisp.
- Do the 24 kHz to 48 kHz resample explicitly (`aresample=48000`, using soxr: `aresample=resampler=soxr:osr=48000` if available), since YouTube/AAC decoders handle 24 kHz but some players mishandle it and the 24 kHz AAC encode I tested had double the join gap.
- Shorts: 1080x1920, <=59 s (already), same flags, audio to -14 LUFS.

## 8. Ranked recommendations (impact vs effort)
1. Single-audio-track architecture: build full narration WAV in Python (Kokoro chunks + explicit silences) -> loudnorm -> optional music -> one AAC 48 kHz encode; mux with video-only concat. High impact (no joins gaps, loudness consistency, exact timing), low-medium effort.
2. Use Kokoro `Result.tokens` start_ts/end_ts (offset by chunk length) to build real cue times and word-highlight ASS. High impact (caption sync, Shorts retention), low effort, zero compute.
3. Loudness normalisation to -14 LUFS / -1.5 dBTP via two-pass loudnorm on the whole narration. High impact (YouTube will not boost quiet audio), 20 lines.
4. Pronunciation lexicon (`pronunciations.json` injected into `pipeline.g2p.lexicon.golds`) + fail loudly if espeak-ng missing. High for credibility on proper nouns, low effort.
5. Silences between sections (0.4-0.8 s) and sentence-level newlines. Medium impact, trivial.
6. Styled ASS captions (box, safe margins); upload SRT for long-form via the Data API rather than burning in. Medium impact, medium effort (OAuth caption scope).
7. Encoding: CRF 20 + maxrate, `-g 60`, faststart, AAC 48 kHz 192k. Medium impact, trivial.
8. Background music (YouTube Audio Library, manually curated, attribution file) with sidechain ducking. Medium impact for retention, medium effort, legal/Content-ID care.
9. Replace Kokoro: no. No better Apache/MIT CPU-feasible narrator found; F5-TTS is non-commercial; revisit Chatterbox only if GPU available.

## Open gaps (could not verify)
- support.google.com blocked: YouTube's own loudness statement, upload encoding table, Audio Library licence text, captions API quota were not read at source.
- Kokoro timestamp accuracy and exact CPU RTF on a GitHub runner were not run (no torch). Need a 5-minute smoke test in the real workflow.
- Piper/VibeVoice licence specifics, Incompetech and FMA terms not read at primary source.
