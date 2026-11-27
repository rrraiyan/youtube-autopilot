# R8 code verification (youtube-autopilot, 2026-11-26)
Scripts and media: scratchpad/r8/ (t1.py, t2.py, t3.py, t4.py, t5.py). Repo not modified.

## 1. -stream_loop -1 (render.py:61, :75-76)  CONFIRMED (low severity)
Run: 10 s testsrc clip + 55.0 s silent WAV via render_section -> ffprobe: video 55.000000 s (1650 frames), audio 55.000000 s.
Clip plays 5.5 times (55/10), with a hard cut at each seam. No A/V length mismatch: -t {seconds:.3f} trims both.
footage.py:23/:61 only requires clip duration >= min(section_seconds, 5), so a 5 s clip over a 55 s section loops 11x.

## 2. concat -c copy of separately encoded AAC (render.py:81-84)  NOT A BUG (about +40-50 ms total)
3 title-card sections (20.37, 33.11, 17.90 s WAVs, sum 71.380 s): concat video 71.380013 s, audio 71.422667 s.
`ffmpeg -v warning -i video.mp4 -f null -` printed nothing (no timestamp warnings).
Audio packets at the joins (20.3947, 53.5227) are contiguous: AAC priming of -0.042667 s per segment, but concat keeps pts continuous, with a short truncated last packet of each segment and no gap.
9 sections of 40-60 s noise (sum 449.594 s): video 449.608 s, audio 449.661 s, so +53 ms audio over 9 joins, no drift growth.
Mixed clip (24 fps source) + card + clip: 34.200 s video, 34.243 s audio vs 34.2 expected, no warnings.

## 3. Caption timing by character share (render.py:28-40)  CONFIRMED (limitation; drift quantified)
Cue times are linear in character count and ignore sentence pauses, so any cue boundary drifts by p*(j - n*c_j/C) (p = pause per sentence, j sentences done, n sentences, c_j/C char share).
Simulation (t4.py, 200 random 9-sentence sections of ~58 s, 15 chars/s speech, assumed 0.4 s pause after each sentence, unverified for Kokoro):
mean worst-case drift 0.68 s, p95 1.06 s, max 1.26 s. With pause 0 the drift is about 0 (only phoneme/char mismatch, a few tenths of a second).
Captions would lead or lag by up to about 1 s mid-section and resync at the end. Real Kokoro pause length not measured (no TTS).

## 4. Resumability  CONFIRMED (no resume)
pipeline.py:43 write_script -> script held in memory only; write_package (script.json) is called only at :52 (issues) or :87 (after all renders and Shorts).
Test t3.py: voice raises on section 2 -> RuntimeError; files left: work/section_0/1 .wav/.mp4/.srt only. No script.json, no metadata.json.
__main__.py:49-57 writes issues.json {"check":"run"} only if out/<slug> exists (it does, work.mkdir at pipeline.py:55); it holds only the error text.
Re-run: pipeline.py:38 rmtree(work) deletes the rendered sections, so nothing is reused.
Re-run LLM cost: 2 calls (script + policy), 3 if script retry fires (script.py:73-75), plus retries counted by item 5. Research is cached on disk (cache/), so no LLM cost there. The new script differs, since LLM output is nondeterministic.
Measured: failed run llm.calls = 2; re-run llm calls = 2.

## 5. GeminiLLM 429 (llm.py:29-42)  CONFIRMED
MockTransport always 429: 4 HTTP posts, sleeps [5, 20, 60] (85 s total), then RuntimeError("Gemini request failed with status 429"). `self.calls += 1` at llm.py:30 is inside the loop, so calls == 4 for one logical request. This inflates metadata llm_calls and the "AI calls" print.
The 429 body is not inspected, so a daily-quota 429 (non-recoverable) is retried exactly like a per-minute one. Network exceptions (httpx.TimeoutException) are not retried (raise immediately); 5xx are retried.

## 6. Shorts selection (pipeline.py:71-76)  CONFIRMED (edge cases, none flagged)
- Duplicate picks [0,0]: check_limits only checks len in (2,3) and range (checks.py:91-98), no uniqueness. Result: 1 Short (short_0.mp4), issues == [].
- All sections > 59 s: 0 Shorts, issues == [] (exit 0).
- Only one section <= 59 s: 1 Short, no issue.
- Out of range or negative index is caught earlier by check_limits (no IndexError): NOT a bug.
- With [0,0] the loop at pipeline.py:77 renders short_0 twice (second move overwrites it) and check_media runs on it twice; only 1 file results.
Shorts' audio <= 59 s, so the -t cap at render.py:76 never truncates speech.

## 7. research.fetch_sources (research.py:42-50, 61-66, 89-93)  mostly NOT A BUG, one CONFIRMED edge
- Missing "extract" key (page without extract, or "missing" page): KeyError at research.py:66 is caught at :92, source skipped. Test: 3 titles (no extract, missing page, valid) -> only the valid one returned. If all fail -> RuntimeError("no sources found for x"). NOT A BUG.
- Empty extract "": ValueError at :48, skipped.
- Cached file that is empty/whitespace: _cached returns path.read_text() at :45 without the emptiness check (only done for fresh loads at :47). Test: cache file "" -> Source text '' is returned and used; the cache never self-heals. Consequence: the LLM is prompted with an empty source, check_claims fails with "quote not found" (checks.py:49), wasting 2+ LLM calls. Reachable only via a truncated write (write_text at :49 is not atomic) or cancelled run whose cache gets saved. CONFIRMED, low severity.

## 8. Workflow
- cache/save with existing key: toolkit cache.ts catch block: ReserveCacheError -> `core.info("Failed to save: Unable to reserve cache with key ..., another job may be creating this cache")` (fetched from actions/toolkit main, line ~602). Step does not fail, no error. NOT A BUG as to failure; but with a fixed key the cache is immutable (comment at make-video.yml:28 acknowledges it).
- Related real consequence: save runs with `if: always()` (make-video.yml:47). The first run that fails early (e.g. missing key, before the Hugging Face model download) saves a near-empty cache under autopilot-cache-v1 and every later save is a no-op, so the model and footage never get cached. CONFIRMED (workflow flaw, acknowledged shortcut).
- Artifact exclusion `!out/**/work/**` (make-video.yml:58-60): upload-artifact v4 supports `!` exclusion patterns (documented). I could not execute @actions/glob (npm install was blocked by the tool sandbox), so the syntax is UNCLEAR by execution, believed correct by docs. Note the consequence: on failure work/ is deliberately not uploaded, so rendered sections are lost for debugging.
- Minor: `read -ra urls <<< "$URLS"` (make-video.yml:43) reads only the first line if URLs are newline-separated; input says "separated by spaces", so fine.

## 9. Other correctness findings
- Found nothing that is a clear crash or wrong-output bug beyond the above.
- Minor, shown by reading: check_claims (checks.py:49) is a substring test on normalised text, not word-bounded, so a quote could match mid-word. Not demonstrated to matter (min 20 chars).
- Real consequence of render.py:75: audio is ~0.04 s longer than video after concat (item 2); harmless.
