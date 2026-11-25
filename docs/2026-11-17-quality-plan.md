# Quality plan: from "screensaver" to videos that stick

Date: 17 November 2026. Status: **draft, waiting for approval. No code has been changed.**

Labels: **(verified)** = checked on the official page or in the code; **(reported)** = third-party sources only, may be wrong; **(to check)** = must be confirmed in the step that needs it.

---

## 1. Why this plan exists

The first real video looks like a screensaver and the content feels bland. Reading the code shows why:

| Problem | Cause in the code (verified) |
| --- | --- |
| Same footage for minutes | `render.py` loops **one** stock clip under each 60–170 second section |
| Clips don't match, repeat | `footage.py` takes the first long-enough search hit; no repeat check |
| Nothing explains anything on screen | Only clips and captions; no maps, images, numbers or titles |
| Bland, Wikipedia-like script | `script.py:62` sends only the **first 6,000 characters** of each of 3 Wikipedia articles |
| Flat rhythm | Prompt demands "8 or 9 sections, 120 to 170 words each"; no hook or payoff |
| Script written once | No critique or rewrite step; cheapest model (`flash-lite`) |
| Captions drift | Caption timing is estimated from text length, not the real speech |

## 2. What has been decided (owner, 17 November 2026)

- **Format:** interactive explainers. Each video ends with a specific question; later, viewers' comments suggest the next topic, for owner approval.
- **Niches:** Geography ("why the world looks like this"), History mysteries, Science "what if". Each is a **profile** (a settings pack). More can be added later without code changes, unless they need a new kind of visual.
- **Channels:** three eventually; **one for now**. One test video per niche decides which launches first.
- **Order:** quality first (this plan), then the rest of the engine (comment loop, queue, schedule, approval dashboard).
- **Budget:** $0 for now. Any paid upgrade is priced and approved first.
- **Approval:** the owner watches and approves every video.
- **Visuals:** real visuals per niche (maps, public-domain images, NASA material, on-screen text). Stock clips only as short, changing filler.
- **AI:** Gemini plus a second free AI provider as backup.
- **Shorts (added 17 November 2026):** each video yields 2–3 Shorts, **cut down from the long video** (no separate Short scripts), **30–60 seconds** each, made for YouTube Shorts; the same files can be uploaded to Instagram/Facebook Reels by hand.
- **Friend's code:** kept as it is wherever possible. Work happens on the branch `improve-quality-and-engine`, in small steps. **Updated 17 November 2026:** the cloud engine will run from the friend's (private) repository, where the owner already has write access, so this branch will be pushed there once the owner approves. **Nothing is pushed or committed without the owner's say-so.** See `2026-11-17-engine-plan.md`.

## 3. Ground rules for every step

1. **Nothing breaks for the friend.** Without a profile, the program behaves as it does today. The shipping playbook becomes the `shipping` profile.
2. **Each step ends with something to watch or read**, and the owner says "continue" before the next step.
3. **Tests stay offline** using the project's existing fakes; the friend's 88 tests (reported) must still pass. New libraries stay small so GitHub's test job (which installs without the voice extras) still works.
4. **Licences are recorded per file.** Credits go into `metadata.json` and the description. From Wikimedia Commons, only public domain, CC0 or CC BY files are used (no "share-alike" files, which add conditions).
5. **The fact check is never weakened.** Each new format must still anchor every section on a quoted source.

---

## 4. The steps

### Step 0 — Set up and measure the starting point (about 1 session)

Nothing has run on this PC yet, and `uv` (the tool that installs the project) is missing.

- Claude asks before installing `uv` and the voice engine (several hundred MB).
- **The owner** creates the `.env` key file themselves (step-by-step guide at the end). Keys are never typed into the chat.
- Run the friend's tests.
- Make **one unchanged video** as the "before" sample.
- **The owner** reads the real Gemini limits for their own key in Google AI Studio. Published figures conflict (reported: anywhere from about 20 to 1,500 requests a day depending on the model), and Google now shows them only per project.

**Done when:** tests pass, a "before" video exists, and we know the real daily AI allowance.

**Results (17 November 2026):**
- `uv` 0.13.8 installed; project and voice engine installed. All **88 tests pass** (6 minutes, mostly loading the voice engine).
- "Before" video, topic "Why the Panama Canal needs lakes": **9 min 10 s**, 1080p, **245 MB**, made in **12.7 minutes** on this PC with 3 AI calls.
- The first attempt was **rejected by the fact check**: the AI reworded one quote ("to be completed by" became "completion by"). The second attempt passed.
- **No Shorts were made:** every section ran over 59 seconds. Confirms the Shorts fix in Step 1.
- Gemini daily limit: **deferred**. The owner could not find it in AI Studio; we will watch for "too many requests" errors instead.

### Step 1 — Quick visual fix: end the screensaver look (first watchable change)

Works for any niche, so it comes first.

- Split each section into **shots of 4–8 seconds**, cut at sentence ends.
- Each shot gets a **different clip**: search returns 5 or more hits; pick by matching tags; never reuse a clip within a video.
- Add **text cards**: section titles and key numbers ("1 in 3 people…") shown large on screen.
- All shots are encoded with the same settings so the final join (which copies without re-encoding) stays clean.

**Better Shorts (cut-downs), first version:**
- Today a Short is a whole section turned vertical and cut off at 59 seconds, so it can stop mid-sentence (verified in `render.py`).
- New: each Short is **30–60 seconds**, starts and ends on a full sentence, opens with a **hook title card** (about 2 seconds, e.g. "This border makes no sense"), and closes with an **end card**: "Full story on the channel".
- Spans may cross section boundaries so the most gripping run of sentences is used.

**Changes:** `footage.py` (choose among hits, no repeats), `render.py` (shots inside a section, text cards, Short hook and end cards), `pipeline.py` (shot list, Short spans). Existing behaviour stays available.
**Done when:** the owner watches a "before vs after" of the same topic (long video and Shorts) and agrees the screensaver feel is gone and the Shorts stand on their own.

**Status (17 November 2026): built, not yet judged on a full video.** Also pulled forward from later steps, at the owner's request:
- Niche profiles (`profiles/geography.md`, `history.md`, `science.md`; `--profile`), replacing the shipping rules.
- One picture description per sentence from the AI, at no extra AI cost.
- Real photos from Wikimedia Commons for named things (public domain, CC0 and CC BY only).
- Captions timed to each spoken sentence.

Results, open questions and next steps are in `HANDOVER.md` at the top of the repository.

### Step 2 — Deeper research and better stories (the content fix)

**Research**
- First AI call writes a **research plan**: the 6–10 questions a curious viewer would ask.
- The engine fetches more sources per question (whole articles are already downloaded; the cut-off happens when the prompt is built). It then picks the **most relevant passages** for each question, instead of the first 6,000 characters.
- Each profile has an **allow-list** of trusted sites (for example Wikipedia, NASA, museum and university pages). The engine does not follow every link.

**Story templates (per profile)**
- Geography: strange map fact → "why?" → reveal, layer by layer → "what about your country? Comment below".
- History mysteries: the puzzle → evidence → 2–3 theories → verdict → "which theory do you believe?"
- Science: "what if…?" → escalation, step by step → surprising end → "what should we test next?"
- **Fact rule for these formats:** every section still rests on at least one quoted fact. Theories and "what if" reasoning must be clearly labelled as such and, where possible, attributed to a named source. Today's check only verifies that quotes exist, so this rule goes into the prompt and a new check.

**Critique and rewrite**
- A second AI call grades the script (hook, surprise, clarity, one idea per section, ending question) and rewrites weak sections once.
- A new check confirms each claim actually says what its quote says (today only the quote's existence is checked).

**Shorts picked by the AI, at no extra cost.** The script call already lists which sections suit Shorts. It will instead return, for each of 2–3 Shorts, the exact sentences to use (30–60 seconds of speech) and the hook text, chosen for the most surprising moment. No extra AI call. The owner compares these Shorts with Step 1's.

**Limits move into the profile.** Section counts, word ranges and Shorts rules are currently fixed in `check_limits` and the prompt. Each profile may set its own; the `shipping` profile keeps today's values.

**Backup AI.** Added in this step **if Step 0 shows Gemini's allowance is too small** for the extra calls.
- **Candidate: Groq.** It has the clearest published free limits (reported: about 1,000 requests and 200,000 tokens a day, but only about 8,000 tokens a minute).
- The per-minute cap is close to the size of one deep prompt, so long calls stay on Gemini and short ones (critique, policy check) can go to the backup.
- Limits, data-use terms and support for structured (JSON) answers must be checked on Groq's own pages (to check).
- OpenRouter's free models are the second option (reported: 50 requests a day).

**AI budget per video (estimate):** research plan 1, script 1–2, critique and rewrite 1–2, claim check 1, policy check 1. That is **5–7 calls**, against about 2–4 today.

**Done when:** the owner reads two scripts on the same topic, old and new, and the new one is clearly more interesting with no unsupported claims.

### Step 3 — Profiles and real visuals per niche

**Profiles:** `profiles/<name>/` holds the playbook, story template, limits, voice, allowed sources and visual style. The program is run with `--profile geography` and so on.

**Visual types added:**
| Niche | Visual | Source (to check each licence on the official page) |
| --- | --- | --- |
| Geography | Maps drawn by code: highlight a country, zoom, arrows, labels | Natural Earth map data (described as public domain, to check) |
| History mysteries | Paintings, old photos and maps with slow pan-and-zoom | Wikimedia Commons (licence read per file) |
| Science | Space images and video; simple size-comparison diagrams | NASA image library (generally free to use, to check; no endorsement implied) |
| All | Text cards, number call-outs, stock clips as filler | Built by code / Pixabay |

- The script's sections gain a **shot list**: each shot says which visual type to use (map of X, image of Y, number card, clip).
- **Shorts (vertical 9:16):** maps re-centre on the highlighted area; wide images are panned across; text cards are re-laid out.
- **Geography's "Never do" list** includes taking sides on disputed borders.

**Done when:** one test section per niche looks like it *shows* what is being said.

### Step 4 — Sound and captions

- **Captions timed to speech.** Kokoro may give word timings (reported, English only; field names to check in the installed package). Fallback, guaranteed to work: speak sentence by sentence and time each caption to its sentence.
- **One voice per profile**, so channels sound different; speed tuned per niche.
- **Quiet background music**, from a licence-safe free source chosen in this step (to check; for example tracks the owner downloads once from YouTube's own Audio Library). Volume is lowered automatically under the voice.

**Done when:** captions stay in step with the voice and the sound no longer feels flat.

### Step 5 — The niche test

- Make one video per niche (Geography, History mysteries, Science) with **the same AI model** for all three, so the comparison is fair.
- **Scorecard (1–5 each):** hook in the first 30 seconds, visuals match the words, learned something new, would watch the next one, no factual doubts.
- The owner scores each; an AI review scores them on the same card as a second opinion.
- **Caution:** one video per niche measures the topic as much as the niche. If two niches score close, make a second video for each.

**Done when:** the owner picks the niche for the first channel.

---

## 5. After this plan: the engine (outline only)

Separate plan, written once Step 5 is done:
- **Comment reader:** reading public comments needs only a free API key (reported; Google's official page to check). It costs about 1 quota unit per 100 comments against 10,000 free units a day (verified: Google's quota page).
- **Next-topic suggestions** from comments, for owner approval, with a fallback topic list while the channel is new.
- Then topic queue, weekly schedule, approval dashboard, alerts, and later automatic upload once Google approves the app.

## 6. Unknowns and risks

| Item | Status | What we do |
| --- | --- | --- |
| Real Gemini daily limit for the owner's key | Unknown | Measured in Step 0 |
| Groq free limits and data terms | Reported | Check official page before use |
| Kokoro word timings | Reported | Sentence-by-sentence fallback |
| Natural Earth, NASA, Wikimedia licences | To check | Official pages; record per file |
| Free music source | To check | Choose in Step 4 |
| Longer render time and bigger files with more shots | Likely | Measure in Steps 1 and 3 |
| YouTube "inauthentic content" judgement | Ongoing risk | Original visuals, real research, owner approval, comment-driven topics |
| Monetisation bar reportedly doubling on 1 February 2027 | Reported | Confirm on YouTube's official page before launch |

## 7. What the owner will need to do (when Step 0 starts)

1. Open https://aistudio.google.com and sign in with your Google account.
2. Click **Get API key**, then **Create API key**, and copy it.
3. (Optional, for stock clips) Sign up at pixabay.com, then open https://pixabay.com/api/docs while logged in; your key is shown on that page.
4. In the folder `E:\Claude\Projects\youtube-autopilot`, create a text file named `.env` (Claude will create the empty file for you).
5. Paste these two lines into it, replacing the placeholders with your keys, and save:
   ```
   GEMINI_API_KEY=your-gemini-key
   PIXABAY_API_KEY=your-pixabay-key
   ```
6. Tell Claude "keys are in". Never paste the keys into the chat.

## 8. Open decisions

- Approve this plan, or change the order of steps.
- Approve installing `uv` and the voice engine on this PC (Step 0).

## Sources

- Groq / OpenRouter free limits: https://openrouter.ai/blog/tutorials/free-llm-apis-compared/ , https://grokified.com/blog/free-llm-api , https://gravity.fast/data/free-llm-api-tiers/
- Gemini free limits (conflicting): https://www.developersdigest.tech/rate-limits/google , https://agentdeals.dev/gemini-api-pricing-changes
- YouTube quota costs: https://developers.google.com/youtube/v3/determine_quota_cost
- Reading comments with a key: https://outlierkit.com/resources/youtube-comments-api/
- Kokoro word timings: https://replicate.com/siegerts/kokoro-tts-82m/readme
- Monetisation change 2027: https://thenextweb.com/news/youtube-partner-program-doubles-entry-requirements-2027
