# R4: Footage and visuals for the shipping explainer pipeline (as of 2026-11-26)

Evidence labels: MEASURED = I ran it in this sandbox (4 vCPU, Python 3.13, ffmpeg 5+, PyPI/HF/raw.githubusercontent reachable).
VERIFIED = confirmed from a primary page/search result I saw. REPORTED = secondary source or my background knowledge, not confirmed.
Network limits in this session: pexels.com, pixabay.com, support.google.com, api.dvidshub.net, nasa.gov, archive.org, msi.nga.mil were NOT reachable (proxy 403 / DNS), so licence and API details for those come from WebSearch snippets only. Nothing about live API payloads was tested.

## 0. What the repo does today (read from source)
- `footage.py`: one Pexels (`per_page=5`) or Pixabay (`per_page=5`) call per section; returns the FIRST hit with `duration >= min(section_seconds, 5)`. Pixabay search JSON cached 24 h. No tag/title check, no dedupe, no used-clip memory.
- `render.py`: `-stream_loop -1` of that single file for the whole section (50-60 s), scale/crop to 1080p, burned-in SRT subtitles. Fallback is a solid colour card with `drawtext` title. `shorts` re-render the same clip vertically.
- `pipeline.py`: `clip = find(section.visual_query, seconds)` once per section. `Clip` carries only path/page_url/author.
- Consequence: 55 s of one 5-15 s clip looping = visible loop every 5-15 s, plus whatever the top hit is. That is the exact "generic stock + AI voice" pattern YouTube's inauthentic-content wording targets (see sources).

## 1. Footage / image sources

| Source | API | Limits | Licence / duties | Monetisation safety | Maritime depth |
|---|---|---|---|---|---|
| Pexels | REST, key, `/videos/search`; `/v1/search` for photos | VERIFIED default 200 req/h, 20,000/month; unlimited free on request if attribution shown ([help](https://help.pexels.com/hc/en-us/articles/900005852323), [API docs](https://www.pexels.com/api/documentation/)) | VERIFIED free commercial use, no attribution needed, may modify; no selling unaltered, no implying endorsement, identifiable people not in bad light/political ([help](https://help.pexels.com/hc/en-us/articles/360042332714-What-are-the-rules-for-using-Pexels-photos-or-videos)). API terms ask for a link back to Pexels (VERIFIED via docs snippet) | Good. Not Content-ID-registered as far as I know (REPORTED) | Decent: containers, ports, cranes, aerial ships; many drone clips. Video objects have no tag list; `url` slug is the only text (REPORTED; code uses `video["url"]`) |
| Pixabay | REST, key, `/api/videos/` | REPORTED 100 req/60 s (third-party SDK docs); older docs required 24 h caching and no hotlinking (repo already caches) ([docs](https://pixabay.com/api/docs/)) | VERIFIED no attribution needed; no selling/distributing standalone, no trademarks, no misleading use, recognisable people caution ([licence](https://pixabay.com/en/service/license/)) | Good. Same Content-ID caveat as above is unknown | Moderate. Has `tags` string per hit (REPORTED) which is the best free relevance signal |
| Wikimedia Commons | MediaWiki Action API (`generator=search&gsrnamespace=6&gsrsearch=...&prop=imageinfo&iiprop=url|extmetadata|mime`), no key; send a descriptive User-Agent | Soft limits; be polite (REPORTED) | Per-file licence in `extmetadata` (`LicenseShortName`, `Artist`, `AttributionRequired`; fields may be HTML or missing) ([CommonsMetadata](https://www.mediawiki.org/wiki/Extension:CommonsMetadata/en)). Filter to PD / CC0 / CC-BY / CC-BY-SA; CC-BY needs on-screen/description credit; CC-BY-SA video in a derivative can pull share-alike questions, avoid SA | Safe if you filter and store the credit | Best maritime depth of any free source: ship photos, port aerials, historical prints, maps, diagrams. Few videos, many images |
| DVIDS (US military) | REST `api.dvidshub.net/search?api_key=...&q=...&type=video`, free key via signup, asset API by id ([docs](https://api.dvidshub.net/docs/search_api)) | VERIFIED "access currently open"; no numbers seen | NOT verified as blanket public domain. Uploader certifies cleared for public release ([ToS](https://api.dvidshub.net/docs/tos)); US-government works are usually PD but DVIDS also hosts contractor/foreign material. Check per-asset | Medium: use only items credited to DoD units; keep credit line | Good for naval/USCG/Military Sealift Command, port ops, heavy-lift; skewed to military look. Video served as HLS/mp4 |
| NASA Image & Video Library | `images-api.nasa.gov/search?q=&media_type=image|video`, no key (REPORTED) | REPORTED ~1000 req/h | VERIFIED generally not copyrighted in US, but no implied endorsement, logos restricted, third-party material excluded ([guidelines](https://www.nasa.gov/multimedia/guidelines/index.html)) | Safe with a credit | Earth-from-orbit, hurricanes, night lights; no ships beyond a few |
| NOAA (Photo Library, Ocean Exploration video, Ship tracker docs) | Mostly web/ArcGIS REST; no unified video API | n/a | US-gov PD with some third-party exceptions (REPORTED) | Safe with credit | Research vessels, weather, ocean charts. Niche |
| Internet Archive | `advancedsearch.php` + metadata API, no key | Polite | Mixed. Filter `licenseurl` / `collection:prelinger` (ephemeral films, mostly PD or CC) (REPORTED). Check each item's rights | Medium. Old film is a good originality lever; verify PD per item | Strong for archival: 1940s-80s dock and container-era films |
| Coverr | Website; no public API I could find | n/a | VERIFIED vendor says monetised YouTube use is allowed, not resale ([Coverr](https://coverr.co/stock-video-footage/youtube)) | Good | Small library; manual curation only |
| Mixkit (Envato) | No API | n/a | REPORTED free licence, attribution not required, but some "Restricted" clips; check per clip | OK manually | Small |
| Videvo | Now redirects to Magnific/Freepik video area (REPORTED); mixed free/premium and attribution licences | n/a | Per clip | Avoid for automation | Not worth it |
| Openverse | `api.openverse.org` aggregates Commons, Flickr CC, etc., image only | Anonymous low rate, free key available (REPORTED) | Returns licence per item | OK with filtering | Image search convenience over Commons |
| IMF PortWatch (data, not footage) | ArcGIS FeatureService `Daily_Chokepoints_Data` (query `where=1=1&f=json`, 1000 rows/call) | 1000 records per call | VERIFIED free; recommended credit "Sources: UN Global Platform; IMF PortWatch" ([service info](https://services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/Daily_Chokepoints_Data/FeatureServer/info/itemInfo?f=pjson)) | n/a | Daily transit counts for Suez, Panama, Hormuz, etc. Best live data for cards/charts |

Takeaways: keep Pexels + Pixabay for B-roll; add Wikimedia Commons (images and maps, with licence filter) and Internet Archive/DVIDS only as curated or verified extras. Do not build a Mixkit/Coverr/Videvo scraper (no API, ToS risk).

Licence-safe guard (recommended): store `{source, id, page_url, author, licence}` per asset in `package`, auto-generate a "Footage credits" block for the description, and reject Commons items whose licence is not in an allowlist `{CC0, PD-*, CC BY 4.0/3.0, CC BY 2.0}`.

## 2. Shot pacing

Evidence is weak and mostly vendor blogs ([AIR](https://air.io/en/youtube-hacks/advanced-retention-editing-cutting-patterns-that-keep-viewers-past-minute-8), [Opus test](https://www.opus.pro/blog/does-b-roll-increase-watch-time), [CapCut guide](https://www.capcut.com/create/b-roll-pacing-educational-videos)). REPORTED consensus: visual change every ~5-10 s, a bigger "pattern interrupt" (new visual type, map, number card) every 30-60 s; the one controlled test found ~40 % B-roll coverage best and B-roll that does not illustrate the narration hurts retention. There is no hard "3-5 s" rule for explainers. Relevance beats cut rate.

Practical target for this channel: median shot 6-8 s, range 4-12 s, so a 55 s section = 6-9 shots, with at least one non-stock shot (map, card, still with Ken Burns, chart) per section.

How to get several visuals per section:
1. Split the section narration into sentences (already done for SRT). Group 1-2 sentences per shot until ~6-8 s of audio (use the SRT timings `captions_srt` already computes). LLM emits `visuals: [{sentence_idx, kind: stock|map|card|still|chart, query, params}]` instead of one `visual_query`.
2. Cut different segments of one clip: ffmpeg `-ss <in> -t <dur> -i clip` with in-points spread across the clip (e.g. clip 20 s long gives three 6 s segments with no repeat). Never use `-stream_loop` unless clip < shot length; if looping is unavoidable, crossfade or use ping-pong (`reverse` + concat) rather than hard repeat.
3. Slow zoom/pan on stills (Commons photos): MEASURED `zoompan` on a 3000x2000 still, 6 s, 1080p30 = 4.0 s wall; `crop` with a time expression = 5.5 s wall (see sketch). Alternate in/out and left/right so successive stills differ.
4. Same query, different results: request `per_page=15-20`, take top-N distinct ids not used earlier in this video or the last K videos (store a `used_assets.json` in the cache / artifact).
5. Render each shot to a short mp4 with identical codec params, then concat with `-c copy` (current approach), so cost stays near current speed. Add 0.25 s crossfade only between different kinds (needs re-encode, optional).

```python
# render shot: segment of a clip, no loop unless needed
def render_shot(clip, start, dur, out, w=1920, h=1080):
    _run(["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", clip,
          "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=30",
          "-an", *VIDEO_OUT_NOAUDIO, out])

# Ken Burns on a still, no zoompan jitter (MEASURED 5.5 s for 6 s)
def ken_burns(img, dur, out, direction=1):
    x = "(iw-1920)*t/%d" % dur if direction > 0 else "(iw-1920)*(1-t/%d)" % dur
    _run(["-loop","1","-framerate","30","-t",str(dur),"-i",img,
          "-vf",f"scale=2304:-2,crop=1920:1080:x='{x}':y='(ih-1080)/2'",
          "-c:v","libx264","-preset","veryfast","-pix_fmt","yuv420p",out])
```
Audio: keep narration as one section WAV and mux after concatenating the section's silent shots (shot durations must sum to the WAV length, adjust last shot).

## 3. Relevance ranking on CPU

Cheapest to most expensive; use in this order:
1. Query quality (free, biggest win). Have the LLM write 2-3 alternative queries per shot ("container crane at port", "gantry crane lifting container", "container terminal aerial") plus negative terms; run them in order until a candidate passes the filters.
2. Metadata filters: Pixabay `tags`, Pexels `url` slug words, duration >= shot length, resolution, aspect. Score = overlap of query keywords (stemmed) with tags/slug; reject hits with zero overlap. Hard-block words per topic ("sunset", "beach", "wedding", "drone city night") learned from bad outputs like the sunset canal.
3. API order is relevance-ish already (REPORTED), but top-1 is what failed in the first video, so rank top 15-20 yourself.
4. CLIP re-ranking of preview frames. MEASURED here (4 vCPU, torch CPU, open_clip 4.2.2):
   - Install: CPU torch wheel from `https://download.pytorch.org/whl/cpu` took 18 s; venv with torch+open_clip = 1.2 GB on disk (torch alone 747 MB). PyPI default x86 torch wheel is 539 MB download ([PyPI](https://pypi.org/project/torch/)), the CPU index is smaller but still large. Cache the venv/pip cache with `actions/cache`.
   - `ViT-B-32 laion2b_s34b_b79k`: 151 M params, ~600 MB weights, load 8 s, ~157 ms per image batch-24, text encode 4 prompts ~0.85 s (first call, includes warm-up). Sanity check: a world-map frame scored 0.344 for "a world map with a shipping route" vs 0.211 "container ship", 0.114 "crane", 0.130 "sunset canal": directionally correct.
   - `MobileCLIP-S1 datacompdr`: 85 M params, 10.6 s load; 448 ms/img un-reparameterised (slower than B-32 here; the published speed-up needs reparameterising and was measured on an iPhone, [Apple](https://github.com/apple/ml-mobileclip)). Not worth it on CPU.
   - Budget: 20 candidates x 3 preview frames = 60 images ~ 10 s per shot at 157 ms, so 8 shots x 8 sections ~ 10 min on 4 vCPU; with 2 vCPU (private-repo runners) roughly double. Reduce: 8 candidates x 1 frame (the API's preview picture, `image`/`videos.tiny.thumbnail`, no video download) = ~1.3 s per shot. Only download the winner.
   - Lighter alternative: `fastembed` + `Qdrant/clip-ViT-B-32-vision` ONNX (~0.34 GB, REPORTED by [Qdrant docs](https://qdrant.tech/documentation/embeddings/fastembed/)); onnxruntime wheel is 28 MB ([PyPI](https://pypi.org/project/onnxruntime/)), so install is ~400 MB total instead of 1.2 GB. Not benchmarked by me. Recommended if CLIP is adopted.
   - Use CLIP only as a veto plus tie-breaker: accept if cosine(frame, query text) is within top-3 and above a threshold calibrated on 20 hand-labelled examples; otherwise fall to a map/card/still. Zero-shot CLIP is weak on abstract queries ("global supply chain"), so route those to maps/cards by `kind`, not to stock.
5. Dedupe: keep `seen_ids` per video and in a persistent file; also perceptual-hash (e.g. `imagehash.phash` on the preview) to catch near-duplicate uploads by the same author. Cap 1 clip per author per video.

```python
# candidate scoring sketch
def score(hit, q_terms):
    text = (hit.get("tags","") + " " + slug(hit["pageURL"])).lower()
    overlap = sum(t in text for t in q_terms) / len(q_terms)
    return overlap  # then CLIP on top-8 preview thumbnails only
```

## 4. Programmatic maps, route animations, charts

Packages (VERIFIED on PyPI): `searoute` 1.6.0 (Apache-2.0, deps geojson + networkx), `cartopy` 0.26.0 (needs Python >=3.11, downloads Natural Earth at runtime), `geopandas` 1.2.0, `open-clip-torch` 4.2.2.

MEASURED here:
- `pip install searoute matplotlib numpy pillow shapely pyshp` fine; `searoute` Shanghai to Rotterdam: first call 1.1 s (graph load), later calls 0.03 s; 157 vertices; 10,591 nm default.
- Gotcha: `restrictions` defaults to `['northwest']` (Arctic). Passing `restrictions=['suez']` alone returns a route via the Arctic (max latitude 78 N, 8,373 nm). To model "Suez closed -> Cape of Good Hope" pass `['northwest','suez']` (13,510 nm, 25,021 km). Check `route.geometry.coordinates` max latitude when scripting. Other restriction keys exist for panama, malacca, etc. (check `searoute` README; not verified).
- Natural Earth land: `raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_110m_land.geojson` 138 KB, `ne_50m_land.geojson` 1.6 MB; also `naturalearth.s3.amazonaws.com/110m_physical/ne_110m_land.zip`. Both reachable from the runner. Public domain ([naturalearthdata.com](https://www.naturalearthdata.com/about/terms-of-use/), REPORTED). Commit the 50 m geojson into the repo to avoid network risk.
- Pure-Pillow renderer (no cartopy, no matplotlib per frame): 1080p30, 6 s route animation = 180 frames: 3.5 s wall with 110 m, 4.6 s with 50 m on 4 vCPU (ffmpeg libx264 veryfast piped from rawvideo). Output 56-66 KB. A 2-vCPU runner would be ~2x. Rendered frame looked correct (red route Shanghai to Gulf of Aden mid-animation, dots at ports, labelled).
- Code used (full script at `/tmp/claude-0/-home-user-youtube-autopilot/6435c6aa-3455-562e-bfaf-34db6b18c7c6/scratchpad/w/routeanim.py`): Mercator projection function, fit-to-route viewport, land polygons drawn once into a base image, per-frame `ImageDraw.line` of the partial polyline with smoothstep easing, frames piped to `ffmpeg -f rawvideo`.

```python
route = searoute.searoute(origin_lonlat, dest_lonlat, units="naut", restrictions=["northwest"])
coords = route.geometry.coordinates          # [[lon,lat],...]
# project -> px list; cumulative length; per frame draw partial line + moving dot; pipe RGB to ffmpeg
```
Add-ons, each ~10-30 lines: port labels, a pulsing chokepoint ring (Suez, Panama, Malacca, Hormuz), a second red-dashed alternative route (Cape) with length/time delta (`route.properties['length']`, `duration_hours` at 24 kn default via `speed_knot`), camera zoom by changing the viewport per frame (cheap because base can be re-rendered at 1.5-2 s per frame only if you re-draw land; instead pre-render a 2x base and crop-scale). Great-circle projections via cartopy are prettier but cartopy+shapely+pyproj adds install weight and Natural Earth download logic; not needed for 2D explainer maps.

Port coordinates: NGA World Port Index (Pub 150), ~3,700 ports, public domain (REPORTED: Wikipedia and a 2009 edition's "no copyright claimed"); published as Access DB and Shapefile at msi.nga.mil/Publications/WPI ([overview](https://en.wikipedia.org/wiki/World_Port_Index)). I could not reach msi.nga.mil to test download or confirm a CSV. Fallback: ship a hand-made `ports.json` of ~60 ports (UN/LOCODE, lon, lat) in the repo; searoute also has its own port set (`include_ports`, REPORTED parameter name from signature).

Charts and number cards (all CPU, seconds per card):
- Number card: Pillow or ffmpeg `drawtext` with a counter driven by `eval`/`%{eif}` (animated count-up) over a solid brand-colour background; 3-4 s, ~1 s render.
- Bar/line chart race or growing line: matplotlib with `Agg`, render N frames to a pipe, or draw bars in Pillow (faster, ~3 s for 6 s of frames). Use `FuncAnimation` only for low frame counts; matplotlib per-frame is ~30-60 ms at 1080p (REPORTED, not measured).
- Data sources (free): IMF PortWatch chokepoint transits and port calls (VERIFIED free; ArcGIS query, 1000 rows/call, credit "IMF PortWatch"); UN Comtrade (free key, limits conflict across sources: 100 calls/day or 500 records without key, check [comtradeapi.un.org](https://comtradeapi.un.org/); REPORTED); UNCTAD maritime statistics and World Bank LSCI (not checked, REPORTED to be downloadable CSV/API); EIA/FRED for fuel prices (not checked). Always cache and print source + retrieval date on the card (also helps the existing `check_claims`).

## 5. Thumbnails ($0)
- Pillow template: 1280x720 JPG <2 MB (YouTube limit, REPORTED), frame = best map/stock still with dark gradient, 3-5 word bold headline in a heavy free font (Inter/Anton/Bebas Neue, SIL OFL, commit the TTF), accent chevron/arrow, high contrast, one focal object. Generate 3 variants (different crop and headline wording, one map-based, one photo-based). Effort: ~80 lines, < 1 s each. Ship fonts in repo; the current `FONT_CANDIDATES` only finds DejaVu on the runner.
- Free AI image API from CI: nothing reliably free and licence-clear that I could confirm. Search coverage says free tiers are test-level, some non-commercial/watermarked; Cloudflare Workers AI free allowance conflicting between sources ([summary](https://blog.laozhang.ai/en/posts/free-ai-image-generation-api)). Local Stable Diffusion/FLUX on a CPU runner is minutes per image and 2-6 GB model download; not recommended. Prefer deterministic Pillow plus real photos/maps, which also supports originality.
- YouTube "Test & Compare": VERIFIED by [YouTube Help](https://support.google.com/youtube/answer/13861714) existence and news that it began mid-2024 and was expanded (via search results [TechCrunch 2024-06-12](https://techcrunch.com/2024/06/12/youtube-creators-can-test-multiple-video-thumbnails), [Tubefilter 2025-07-16](https://www.tubefilter.com/2025/07/16/youtube-feature-test-and-compare-titles-thumbnails/)); a later help page "A/B test titles & thumbnails" ([help](https://support.google.com/youtube/answer/16391400)) suggests titles can be tested too. REPORTED: up to 3 thumbnails, desktop Studio, needs "Advanced features" enabled, test starts at publish, winner by watch-time share, not for made-for-kids/private. It is a Studio UI feature; I found no public YouTube Data API to start a test, so it is manual. `thumbnails.set` (Data API) sets one thumbnail only. I could not confirm current eligibility for a brand-new channel; check in Studio.

## 6. Recommended visual system

Per 8-10 min video (8 sections), target about 60-70 shots:
- 35-40 % stock B-roll segments (Pexels/Pixabay, relevance-filtered, distinct ids, no loops)
- 15-20 % route/map animations (1 per section that mentions a lane, chokepoint or distance; 4-8 s each)
- 10-15 % data cards (number count-ups, bar/line from PortWatch/Comtrade, source line)
- 15-20 % stills with Ken Burns (Commons photos, charts, historic images; credit on description)
- 5 % text/definition cards (term + one-line meaning), also used as chapter titles
Rules: at least 1 non-stock shot per 15 s; no stock clip twice in a video; max 1 map type repeated back-to-back; keep a credits file.

Build effort and impact (my estimates):
1. Multi-shot sections + no-loop segments + dedupe + better queries/tag filter. Effort 1-2 days. Impact high (fixes the observed failure, 4/8 repeated clips, loop).
2. Route-map animation module (searoute + Pillow), driven by LLM-emitted `{kind: map, origin, dest, avoid}`. Effort 1-2 days (+ port table). Impact high, strongest originality lever; ~5 s render per map.
3. Number/chart cards from PortWatch + script-supplied numbers. Effort 1-2 days. Impact high, medium for originality (real data).
4. Commons stills + Ken Burns + licence allowlist + credits block. Effort 1 day. Impact medium-high.
5. Pillow thumbnail generator with 3 variants, manual Test & Compare. Effort 0.5 day. Impact medium.
6. CLIP re-rank via fastembed/ONNX. Effort 1 day + calibration. Impact medium (after #1 the gain shrinks). Adds 400 MB-1.2 GB install and several minutes per run.
7. DVIDS/Internet Archive curated extras. Effort 1 day each, medium impact, licence checking needed.

## Sources
- Pexels API limits: https://help.pexels.com/hc/en-us/articles/900005852323 ; docs https://www.pexels.com/api/documentation/ ; rules https://help.pexels.com/hc/en-us/articles/360042332714-What-are-the-rules-for-using-Pexels-photos-or-videos
- Pixabay licence/API: https://pixabay.com/en/service/license/ ; https://pixabay.com/api/docs/
- DVIDS: https://api.dvidshub.net/docs/search_api ; https://api.dvidshub.net/docs/tos
- NASA: https://www.nasa.gov/multimedia/guidelines/index.html
- Commons metadata: https://www.mediawiki.org/wiki/Extension:CommonsMetadata/en
- Coverr YouTube: https://coverr.co/stock-video-footage/youtube
- YouTube inauthentic content: https://techcrunch.com/2025/07/09/youtube-prepares-crackdown-on-mass-produced-and-repetitive-videos-as-concern-over-ai-slop-grows ; https://www.plagiarismtoday.com/2025/07/08/youtube-targets-inauthentic-content/
- Pacing: https://www.opus.pro/blog/does-b-roll-increase-watch-time ; https://air.io/en/youtube-hacks/advanced-retention-editing-cutting-patterns-that-keep-viewers-past-minute-8
- PortWatch: https://services9.arcgis.com/weJ1QsnbMYJlCHdG/ArcGIS/rest/services/Daily_Chokepoints_Data/FeatureServer/info/itemInfo?f=pjson ; https://portwatch.imf.org/pages/faqs
- WPI: https://en.wikipedia.org/wiki/World_Port_Index
- MobileCLIP: https://github.com/apple/ml-mobileclip ; fastembed CLIP: https://qdrant.tech/documentation/embeddings/fastembed/
- Test & Compare: https://support.google.com/youtube/answer/13861714 ; https://techcrunch.com/2024/06/12/youtube-creators-can-test-multiple-video-thumbnails
