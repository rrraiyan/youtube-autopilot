# Cloud runs on Modal (CPU)
1. One-time: put MODAL_TOKEN_ID / MODAL_TOKEN_SECRET in `.env`, export them, then create the secret `autopilot-keys` from the pipeline keys in `.env` (not the Modal tokens): `modal secret create autopilot-keys --force GEMINI_API_KEY=... PIXABAY_API_KEY=... ...`.
2. Run (from the repo root): `PYTHONUTF8=1 uv run --with modal modal run cloud/modal_app.py --profile history --topic "..."`.
3. Re-render an existing package: add `--from-package test-videos/<folder>` (uploads everything but the mp4s and work folder).
4. Image check: `modal run cloud/modal_app.py::smoke`.
5. Outputs land in `out/cloud/<topic-slug>/` (mp4, json, jpg). The full package also stays on the Modal volume `autopilot-out` (`/out/<job>`).
6. `src/`, `profiles/`, `playbook.md` are uploaded on every run, so code edits need no image rebuild. Only dependency changes rebuild the image (first build takes minutes).
7. Model weights (open_clip, Whisper, Kokoro) and downloads live on volume `autopilot-cache`, fetched once.
8. Cost: CPU $0.0000131 per core-second plus memory (modal.com/pricing); a job on 8 cores is about $0.38 per hour of run time, drawn from the free credit.
9. Limits: CPU only (Whisper/Kokoro/CLIP are slower than on a GPU), 1 hour timeout, 8 cores / 16 GB, dependencies in `modal_app.py` mirror `pyproject.toml` by hand.
10. Sections, Shorts and reels render in parallel containers. A job stops early if the picture-relevance model cannot load (override: `--allow-no-relevance`). Needs a Modal login only; no card for CPU.
