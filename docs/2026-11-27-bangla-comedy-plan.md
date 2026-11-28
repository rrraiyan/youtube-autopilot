# Plan: Bangla daily-life comedy series (draft, 27 November 2026)

Status: **planning only. Nothing is built yet.** Agreed with the owner (Prangon) on 27 November 2026.

## 1. Decisions so far

| Topic | Decision |
|---|---|
| 3D animation | Paused, kept as it is (branch `feat/animate-3d`, pull request rrraiyan/youtube-autopilot#2 untouched). |
| Format | Still pictures (not animation), 2D characters in polished settings. |
| First series | Daily-life comedy **in Bangla**. |
| Main character | Upper-middle-class Dhaka man, late 20s, first corporate job, lives with his parents. |
| Humour | Gentle and relatable, with satire (status, traffic, office life, family pressure) and **some absurd moments** (a normal situation escalating to ridiculous). |
| Swearing | **Very little**, mild, to feel real. Never in titles or thumbnails. |
| Language | Dhaka colloquial Bangla with natural English words mixed in. |
| Voice | AI Bangla voices, one per character (if the test shows they sound natural). |
| Length | Both: a 2 to 3 minute episode, cut into 2 to 3 vertical reels of 30 to 60 seconds. |
| Picture method | Decided after a side-by-side test (see section 4). |
| Budget | No real money. Free tiers only. |

## 2. Series bible

The cast was chosen by the owner on 28 November 2026; the options considered are in `docs/2026-11-28-bangla-comedy-cast-options.md`.

- **Tahsin (main character):** late 20s, new job at a Gulshan office, lives with his parents in Dhanmondi. Slim, neat side-parted hair, office shirt slightly too big, lanyard on even at home. Rehearses arguments in the bathroom mirror and loses them anyway. Means well, wants to look successful.
- **Nabila (girlfriend):** short hair, kurta with sneakers, tote bag, iced coffee. Runs his life in a shared Google Calendar and sends voice notes of 4 minutes or more.
- **Anika (the ex):** sunglasses indoors, perfect hair. Now an influencer who posts "healing journey" stories whenever she sees him. She is also now best friends with his mother.
- **Shahana (Ammu):** runs a 300-member family WhatsApp group and a rishta pipeline.
- **Kamrul (Abbu):** secretly on his son's side, publicly on his wife's.
- **Samira (younger sister):** university student; sells his secrets to Ammu for phone recharge.
- **Friends:** **Shuvo** (the one with worse ideas), **Imran** (already married), **Zubair "Zubu"** (sells perfume on Facebook).
- **Mahmud sir (office boss):** ends every meeting with a motivational quote he got wrong.
- **Recurring places:** the family flat (drawing room, dining table, his bedroom), the office, a car in traffic, a café, a relative's wedding.
- **Recurring themes:** marriage proposals (rishta), load-shedding, traffic, office politics, relatives, food delivery, social media, Eid and weddings.
- **Absurd streak:** about one moment per episode where things get ridiculous (the rishta meeting that turns into a business pitch, traffic so long he gets a haircut in the car).
- **Satire guide (flexible):** a joke is a joke, so jokes may poke at class, status, jobs and anyone with power, and the rule can be broken when it's funny.
  - **Religion and groups (owner's decision, 28 November 2026):** allowed **only when it's a proper joke**. The advice given was to keep them off-limits:
    - Bangladesh's 2025 Cyber Security Ordinance reportedly still punishes content seen as hurting religious feelings or inciting religious hatred. Reports conflict, and the final text has not been checked.
    - YouTube removes hatred against groups under its hate speech policy.
  - **Suggested meaning of "proper joke"** (the owner may change it): the joke is about everyday life around religion or a group, such as relatives at Eid, a dawat (a dinner invitation) that never ends, or a neighbour's sermon on parking. It is not about the faith itself, holy figures, or a group being lesser.
  - **Safeguard:** any script touching religion or a group is flagged by the writer and held for the owner's sign-off. The owner already approves every video.
  - Household staff can be funny characters with their own jokes, but are never the butt of class jokes.

## 3. What the engine already has, and what is missing

Already built (Raiyan's `feat/engine`):
- **Story mode** (`story.py`): recurring characters from a series file, hook, twist, two-choice cliffhanger, part 2 follows viewers' choice.
- **AI pictures with reference images** (`story_images.py`): Cloudflare free tier, plus a vision check that redoes bad pictures. No real episode yet, because the free daily allowance ran out during testing.
- **Reels** cut from a longer video, captions, voice, music.

Missing or unproven for this series:
1. **Bangla text on screen: fixed on 28 November 2026** (branch `feat/bangla-comedy`). The word-by-word captions already joined Bangla letters correctly. Titles and cards showed empty boxes, because they were drawn in Arial, which has no Bengali letters. Text with Bangla now gets a Bangla font: Nirmala UI on Windows, Noto Sans Bengali in the cloud (added to the Modal image). Long Bangla titles wrap properly. Not fixed yet:
   - The GitHub Actions workflows don't install the Bangla font. The workflow files can't be pushed with the current GitHub token.
   - Pictures drawn by the Python picture library (maps, contact sheets) still can't join Bangla letters. This series doesn't need them.
2. **Bangla voice.** The free local voice (Kokoro) most likely has no Bangla (not verified). Gemini's voice may speak Bangla on the free tier (not verified, daily limit unknown).
3. **Word-by-word caption timing** was built for English. Untested in Bangla.
4. **Bangla comedy writing quality** is untested; the owner's review of the first scripts matters.
5. **A dialogue format.** Story mode is narrated today; this series needs characters talking to each other (several voices, speech order).
6. **2D character style** (no setting for it yet; story mode is set to "wooden figurines").

## 4. Tests before building (small, free)

1. **Picture test:** 3 sample frames done two ways, judged by eye:
   - A: code draws the characters from a recipe; AI paints the backgrounds once per place.
   - B: AI draws every frame, using reference images.
2. **Voice test:** one short scene in Dhaka colloquial Bangla with English words, in 2 to 3 Gemini voices. Check the free daily limit.
3. **Text test:** Bangla captions with joined letters, rendered correctly.
4. **Writing test:** 3 short scripts from the series bible for the owner to rate.

## 5. Build order (after the tests)

1. Fix Bangla text on screen.
2. Series profile and bible for the new series.
3. Dialogue scripts with several speakers and voices.
4. Picture method chosen in the test, with a consistency check.
5. Episode plus reels, reviewed by the fixer loop, then one pilot episode for the owner.

## 6. Storage

Keep per series only the character and place recipes, backgrounds, story files and finished videos. Temporary frames are deleted once the video passes the checks.

## 7. Still open

- Series name.
- Whether the series gets its own channel or sits under an existing profile.
- When to run the tests (owner's go-ahead).
- Whether Raiyan agrees to the direction (story mode is Raiyan's code).
