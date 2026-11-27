# Chat notes: "Automated video content platform action plan" (PC chat, 16-26 Nov 2026)

Raiyan's main build chat on his PC. These notes come from its full transcript, read on 28 Nov from a PC session. It produced no HTML file. (The only project HTML, Prangon's mindmap, is in `docs/project-mindmap.html`.)

## Decisions, in order

- **16 Nov.** A free system that finds trends, makes videos, uploads them, replies to comments and has a dashboard. YouTube first, in English. Budget "target 0", paid only if it adds "real, exponential value". AI voice kept. Uploads stay manual until Google's API audit. The owner approves each video ("so the model learns"), with a switch to turn that off later. Private GitHub repo with a handover file; Prangon added as collaborator.
- **16 Nov.** First niche: shipping and sea trade. The owner called the first video "not captivating ... i need something trendy. not so niche."
- **17 Nov.** Build the dashboard, trend scanner and comment replies first, and "fix the format later". Cloudflare is used if it's free. The owner picks topics, with an automate switch. Replies are drafts until approved. Built on `feat/engine`; never deployed.
- **17 Nov.** Quality steps 2-5 taken over from Prangon's Step 1. CC BY-SA photos are allowed, with a README warning. Music goes in a folder. Maps are drawn by code. Cloudflare FLUX does the AI pictures.
- **17-19 Nov.** Prangon replaced shipping with three profiles: geography, history and science. Three test videos were made. No niche was picked.
- **25 Nov.** Pivot: "forget youtube. make this an automated video generation pipeline". It makes a full video plus hooked reels, Instagram/Facebook content and brand campaigns, with "social listening level" scraping.
- **25 Nov.** "avoid the paid ai generation". Better, relevant pictures, more motion, and never a text card. The best free voice, with storytelling. Animated story episodes and reels with cliffhangers. A brand mode later, with the structure ready for SaaS "(not right now)". Audience: English, global mix.
- **25 Nov.** Voice: Gemini 3.8 TTS with style tags, then 3.1 Flash, then Kokoro. Story look: layered 2.5D "detailed 3D figurines". GPU skipped ("skip GPU for now"; Modal needs a card for it).
- **25 Nov.** "it has to be cloud based and scalable": Modal, CPU only, $30/month credit, parallel rendering, Groq for word timing.
- **26 Nov.** Checkpoint, then continue from the phone in a cloud chat. Story-mode docs and `.env.example` were pushed so friends can help with their own keys.

## Owner complaints about quality

- 25 Nov: "quality must be way better, better motions, better hook, better script"; "text boxes when the searches cant return anything".
- 25 Nov (story pilot): "animation is very basic, and even inconsistent ... inconsistent ai slop". Story and narration were "alright".
- 26 Nov: "a very poor build to me. it should be more efficient and production grade". Runs were too slow ("60 minutes has been way too much").

## Proposed but never confirmed

- A $5-30/month AI-video budget.
- Launching one product first (a fact-based reel series).
- Hand-posting the existing Shorts and logging views.
- Replacing `HANDOVER.md` with GitHub Issues and a board, making `main` the live branch, and tidying `docs/`.

## Open at the end of the chat (26 Nov)

The niche choice. No video watched or scored. The BY-SA policy. Gemini TTS daily limit. Rotating the keys pasted in chat. Listening, brand mode and thumbnails not built.
