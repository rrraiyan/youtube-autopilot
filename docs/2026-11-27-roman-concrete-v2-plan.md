# Plan: Roman concrete v2, the first publishable explainer

> **Status on 28 Nov 2026: replaced by `docs/2026-11-28-v2-stage-plan.md`**, which keeps workstreams A-G below and splits them between four people. What changed since this was written:
> - PR #3 is merged (`330c04b`), so the base is `feat/engine-v6emyl`, not `ccr-235c6b3e-ljf8aw`.
> - The owner skipped run v1b (§4). All fixes go in first, then one v1 regression re-render as a check, then v2.
> - §6 is decided: the v2 script is written in a Claude Code session and committed, then rendered with `--from-package`. The pipeline's writer stays Gemini.
> - §7 is resolved: the PC chats were read from a PC session on 28 Nov; their notes are in `docs/chats/`.
> - New finding: depth motion never ran in the cloud. The Modal image lacks `opencv-python-headless` (`motion.py` imports `cv2`), and `render._moving_still` swallows the import error, so every still fell back to the fast edge-to-edge pan the owner disliked.

Date 2026-11-27. Status: **plan for owner review. Nothing is built yet.** The build starts after the owner merges PR #3 and gives a reference look (section 8).

## 1. Stage and direction

**Stage:** "Quality v2". One video, "Why Roman concrete outlasts modern concrete", plus its reels, made good enough to publish. This is the gate. These stay frozen until the owner scores v2 as publishable:
- dashboard
- engine scheduler
- comment bots
- story/3D work
- brand mode
- the SaaS layout

**Direction:** the product is the core pipeline, and explainers with standalone reels are its first output. Story, brand and news are later profiles on the same engine.

**Base:** branch `ccr-235c6b3e-ljf8aw` (PR #3 into `feat/engine-v6emyl`). `feat/animate-3d` is 3D story work on its own line and is not needed for this stage.

## 2. What was wrong with v1 (owner, 27 Nov, plus the ledger and the code)

| Owner's words | Cause in the code |
| --- | --- |
| "left to right motion on a still picture … very fast and weird … looked cheap" | `render._still` slides a wide photo from edge to edge over the whole shot, whatever its length. Reel shots are 2-3 s, so on a 9:16 frame that is about 1,000 px/s. `motion.camera` truck and orbit moves also always cover their full distance (`MAX_DISP`), however short the shot. |
| "some shots were shown for way too long, and was irrelevant" | When nothing new fits, `pipeline.Footage.shot` lets `self.last` run on, then `_again` brings back an earlier picture. That happened 34 times in v1: 1,023 of 2,080 candidates were rejected and the free AI picture allowance ran out. |
| "using more videos, more pictures, and motions … relevant, captivating, interesting" | Stock video has almost nothing ancient, so history shots fall back to stills and repeats. |
| "the narration should also be more captivating and storytelling" | The history playbook says "detective-style … calm, never sensational", and the writer is `gemini-3-flash-preview`. |
| (ledger) London "Pantheon Theatre", a TV "Q&A goodnight" screen, a modern bridge | Fixed on 26 Nov (text-picture filter, place names, 16 candidates). Not yet tried on a real run. |
| (owner, today) graphs and charts that make it interactive, engaging, human | Not built. Only number call-outs (text) exist. |

## 3. Workstreams for v2

### A. Motion that looks filmed, not slid (small)
- **Pan speed cap.** A pan moves at most about 3% of the frame width per second, and is never longer than the photo allows. For short shots, the travel scales down with the length.
- **Shots under 3.5 s** get a slow push-in or pull-out only (about 4-6% zoom), with no sideways slide and no orbit.
- **Depth parallax:** scale `MAX_DISP` by shot length, use ease-in-out, and drop `orbit` below 4 s.
- **Vertical reels from wide photos:** use a still crop centred on the subject (the CLIP-scored region, or the image centre), then push in slowly. No edge-to-edge scan.
- **Tests:** pixel travel per second stays under the cap for every move and length.

### B. Every shot relevant, nothing held too long (medium)
- **Topic picture bank.** Before shots are assigned, search 6-10 broad topic queries across Commons, Openverse, The Met, Art Institute of Chicago, Pixabay, Coverr and NASA. For Roman concrete: Pantheon Rome dome, Roman harbour Caesarea, Pozzuoli, Roman aqueduct, opus caementicium, Roman wall core, volcanic ash tuff, lime kiln, modern concrete crack and rebar rust. CLIP-check the candidates once and keep 30-60. Fallbacks draw from the bank, not from "any earlier picture".
- **Hold cap.** One visual is never on screen longer than 6 s (long-form) or 3 s (reels). If no new picture exists, the same picture gets a different crop and move, or a data scene (C) takes the slot.
- **Repeat cap.** A picture appears at most twice per video, never back to back. Report `picture_fallbacks` in `metadata.json` and treat more than 5 as an issue.
- **Archive video.** Add an Internet Archive and Wikimedia Commons video search, keeping only commercial-use licences and recording each one in credits. This adds real moving footage for museum pieces, ruins and harbours.

### C. Graphs, charts and "human" moments (medium, the new piece)
- **The writer marks data beats.** Each beat is a structured directive with numbers taken from the sources, and the narration number check blocks any number not in a source. Planned for v2: 4-6 data scenes in an 8-10 min video, about one every 90 s, plus one or two per reel. Types:
  - `compare_bars`: e.g. "Roman harbour walls: about 2,000 years" vs "modern seawalls: about 50-100 years", animated growth with labels.
  - `counter`: a big number counting up, with a caption and source line.
  - `timeline`: dated events sliding in (Pantheon finished about 126 AD, Vitruvius, Pliny, the 2023 MIT "hot mixing" study).
  - `process`: 3-4 labelled steps that build in turn (quicklime + volcanic ash + seawater → crystals that heal cracks).
  - `map_route` / `map_locate`: the existing `maps.py` with an animated line or pin (Pozzuoli ash shipped to harbours across the empire).
- **Look:** the graphics animate over a darkened, slowly moving topic photo, never on a plain background. That keeps the "never a bare card" rule. Fonts, colours and easing come from the profile.
- **Interactivity:** a "pause and guess" beat before a reveal ("Which lasts longer? Guess before the number appears"), a mid-video question echoed on screen, and the comment question at the end, all supplied by the writer.
- **Renderer:** Pillow (RAQM layout) frames piped to FFmpeg, the same way `maps.py` and the route prototype work. Each scene is 4-8 s and renders in seconds on CPU. A browser-based (HTML/GSAP) renderer stays for later brand templates (assessment §5a).

### D. Storytelling narration (medium)
- **Writer slot.** Claude first, for the owner's own channel (section 6), then `gemini-3-flash-preview` as the fallback. Log which model wrote each script.
- **Concept step first.** Title, hook, the central question, 3 "reveals" and the data beats are chosen before the script is written, and the script must deliver them.
- **History playbook rewrite.** It keeps the rules on accuracy and respect. It replaces "calm, never sensational" with:
  - open on a scene with a person in it (a Roman engineer at Portus, a diver at Caesarea);
  - one open question that runs through the video;
  - a reveal every 45-60 s;
  - stakes that matter today (why modern concrete crumbles);
  - a payoff, then the comment question.
- **Voice tags** change from `[low, tense, unhurried]` to a warmer storyteller direction. Test 2-3 tag sets on one paragraph first, for about 3 Gemini voice calls.
- **Narration fact check:** every number, year and unit in the narration, title, reels and data scenes must appear in a source.

### E. Sound (small)
- Two-pass loudness normalisation to -14 LUFS / -1.5 dBTP, at 48 kHz.
- A 0.4-0.7 s pause between sections.
- Music is on the Modal volume, so cloud runs have it. Today `music/` is not in git, so cloud runs have none. Duck the music under the voice.
- Soft cross-fades on about one cut in four in long-form. Hard cuts stay in reels.

### F. Checks before the owner watches (small)
- Automatic checks:
  - loudness;
  - black or frozen frames;
  - text overflow and safe areas;
  - longest single-visual hold;
  - number of repeats;
  - data-scene numbers matched to sources.
- Claude reviews a contact sheet (one frame every 4 s, plus every data scene) before the owner is asked to watch. The AI scorecard is not trusted (it gave 25/25 to everything).

### G. Bugs from the 26 Nov assessment to recheck on this branch
- 429 retry on daily quota.
- Shorts or reels edge cases.
- An empty cache file treated as a source.
- A fixed cache key in the workflows.

Fix what still applies, and add a test for each.

## 4. Runs

1. **v1b: the existing script, A + B + E only.** Run with `--from-package`, so no AI calls. This isolates the picture and motion fixes and shows whether the 26 Nov picture fixes work.
2. **v2: new concept and script (D), data scenes (C), everything else.** Started with `modal run --detach` from the owner's laptop: cloud chats cannot reach Modal, because its client uses gRPC, which the chat's proxy does not carry.
3. **Owner scoring.** The owner watches v2 in full and scores it on the 5 rows of `docs/niche-test.md`, plus three new rows: motion, data scenes and narration. Then add a ledger row. Publishable means **at least 4/5 on every row**.

## 5. Can it be done tonight?

| Piece | Agent time | Tonight? |
| --- | --- | --- |
| A motion | about 1-2 h with tests | yes |
| B bank + hold and repeat caps | about 2-3 h | yes |
| E sound | about 1 h | yes |
| D writer swap + playbook + concept step | about 2-3 h | yes, if the Claude route is settled (section 6) |
| C data scenes (bars, counter, timeline; map exists) | about 3-4 h | likely, tight |
| B archive-video sources | about 2 h | may slip to tomorrow |
| Modal runs | about 20 min each | needs the owner's laptop |

**Honest answer:**
- A v1b tonight is very likely, once the build starts.
- A full v2 tonight is possible only if the go-ahead (PR #3 merged plus a reference or "use your judgment") comes within about 2 hours. Even then, archive video and polish may come tomorrow.
- The work runs as cheap implementer agents in parallel (A, B and E touch different code from C and D), with an Opus review of each piece.

## 6. Using the Claude subscription

- **How it works, two options:**
  - **Simplest and cleanest:** the script stage runs inside a Claude Code session (cloud or laptop) that writes `script.json` and commits it, then Modal renders with `--from-package`. No token leaves the account.
  - **Fully automatic:** on the laptop, run `claude setup-token` to create a one-year token for the owner's own use. Store it in the Modal secret `autopilot-keys` as `CLAUDE_CODE_OAUTH_TOKEN`, install the Claude Code CLI in the Modal image, and call `claude -p` with JSON output from the writer slot.
- **Usage:** each call counts against the plan's normal usage limits. A video is a handful of calls, which is small.
- **Allowed only for the owner's own channel.** Any client work (brands, publishers) must use a paid API key; the code enforces this per profile. API cost is about $0.15-0.30 per video on Sonnet.
- **Friends pooling their subscriptions: no.** Each subscription is personal. Running your pipeline on someone else's token is account sharing under Anthropic's consumer terms, and puts their account at risk.
- **Legitimate ways to share the cost:**
  - one Anthropic API account that friends top up together;
  - each friend making their own videos in their own sessions with their own plan.

## 7. Access problems to fix (owner)

- **PC or laptop folder.** It still does not show up for this session (the list of shareable folders is empty). On the laptop:
  1. Open the Claude desktop app.
  2. Go to Settings → Claude Code → Remote Control and add the project folder itself. The folder must not be your home folder, and must not be inside a hidden folder.
  3. Keep the app open and online, then say so here and this session will ask to attach it.

  The settings page may not offer adding folders. If not, start `claude remote-control` in a terminal inside the project folder, or continue this work in a session that runs on the laptop.
- **"Automated video content platform action plan".** That chat only answers requests from a trusted device. This session was started from the phone, so it is refused. Any one of these works:
  - open that chat in the Claude app on the laptop and ask it to commit a summary and the HTML file to `docs/` and push;
  - paste the HTML artifact's claude.ai link here, since artifacts can be read;
  - continue the planning from a session started on the laptop.
- **"Video generation quality and product direction" chat:** it is not in the cloud session list (the only sessions are "Process efficiency", "Team collaboration", "Project continuation", "Automated video content platform action plan" and "Multi-model workflow"). It is either the archived action-plan chat or a local-only desktop chat, which needs the same trusted-device route.

## 8. Decisions needed from the owner before the build

1. **Reference look:** 2-3 videos, or a direction: slow cinematic, fast punchy, or graphic- and map-heavy. Without one, the default is "documentary storytelling": slow cinematic motion, a data scene about every 90 s, warm narrator.
2. **Claude route:** session-written scripts (cleanest) or the one-year token in Modal (fully automatic).
3. **Go-ahead** after PR #3 is merged and its checks pass.
