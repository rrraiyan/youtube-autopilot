# Chat notes: "Video generation quality and product direction" (PC chat, 27 Nov 2026)

A short PC chat, read in full on 28 Nov.

## The owner's request

The project felt "disorganized and out of hands". The owner wants a multi-purpose engine: YouTube and Instagram videos, brand campaigns, and automated factual news videos for a publisher such as Prothom Alo (avatars or relevant images and footage). The client handles copyright. "right now the video generation is shit ... better scripts, hooks, and video with motion is still necessary." The owner also asked about the scope of a premium end-to-end SaaS (social listening, a GTM engine, automated campaigns) and about running open-source models in the cloud cheaply.

## What Claude recommended (none of it confirmed by the owner)

- Pick one flagship format and get one video to "someone would pay for this" before adding more.
- Spend about $50-150 a month while building: GPU video clips (Wan 2.2, Apache licence) for hero shots and a stronger writer. Estimates, not measured.
- Don't self-host text models; use an API. Avatars for news: MuseTalk, LatentSync or InfiniteTalk, all on GPU.
- Make Prangon's 3D Blender story work R&D, not the main path.
- News reels for a publisher are the strongest first buyer, because of the fact-checking with quoted sources. That needs editor approval, AI labels and Bangla fixes.
- Freeze for a week and clean up: merge the open PRs, one plan document.

Four questions were left unanswered: monthly budget; whether Prothom Alo is a real lead; whether to park 3D; whether v1 needs Bangla.

## Prangon's mindmap

The owner shared Prangon's mindmap (now `docs/project-mindmap.html`). Claude found it right on the big picture but missing 12 items: the multi-purpose direction, the $0 budget being under review, news as a product, the picture fixes, unmerged branches, keys to rotate, tools (Groq, HyperFrames, Wan 2.2), cloud GPU cost, the GitHub Issues proposal and a "decide the direction" step. The changes were proposed and not made. The owner's next message went to the "Process efficiency analysis" chat, which said the direction was not settled in this chat.
