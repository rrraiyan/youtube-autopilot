import json
import shutil
from pathlib import Path
from typing import Callable

import httpx

from autopilot.checks import check_claims, check_limits, check_media, check_policy, check_similarity
from autopilot.llm import LLM
from autopilot.models import Clip, Issue, Script
from autopilot.package import slugify, write_package
from autopilot.render import concat, render_section
from autopilot.research import fetch_sources
from autopilot.script import write_script
from autopilot.voice import Voice

MAX_SHORT_SECONDS = 59


def _earlier_narrations(out_root: Path, out_dir: Path) -> list[str]:
    earlier = []
    for path in out_root.glob("*/script.json"):
        if path.parent == out_dir:
            continue
        try:
            earlier.append(Script.from_dict(json.loads(path.read_text(encoding="utf-8"))).narration())
        except ValueError:
            continue  # unreadable earlier script: nothing to compare against
    return earlier


def make_video(
    topic: str, urls: list[str], out_root: Path, cache_dir: Path, playbook: str,
    llm: LLM, voice: Voice, find: Callable[[str, float, set[Path]], Clip | None], client: httpx.Client,
) -> tuple[Path, list[Issue]]:
    out_dir = out_root / slugify(topic)
    work = out_dir / "work"
    shutil.rmtree(work, ignore_errors=True)
    for stale in (out_dir / "video.mp4", out_dir / "issues.json", out_dir / "metadata.json", *out_dir.glob("short_*.mp4")):
        stale.unlink(missing_ok=True)

    sources = fetch_sources(topic, urls, cache_dir, client)
    script = write_script(topic, sources, playbook, llm)
    # shortcut: compares only against packages still in out/, which is empty on every cloud run; real history arrives with Phase 3 storage
    issues = [
        *check_claims(script, sources),
        *check_similarity(script, _earlier_narrations(out_root, out_dir)),
        *check_limits(script),
        *check_policy(script, llm),
    ]
    if issues:
        write_package(out_dir, script, sources, [], issues, llm.calls)
        return out_dir, issues

    work.mkdir(parents=True)
    parts, audios, clips, lengths = [], [], [], []
    used: set[Path] = set()  # clips already shown in this video
    for i, section in enumerate(script.sections):
        audio = work / f"section_{i}.wav"
        seconds = voice.speak(section.narration, audio)
        clip = find(section.visual_query, seconds, used)
        if clip:
            used.add(clip.path)
        part = work / f"section_{i}.mp4"
        render_section(audio, clip.path if clip else None, section.narration, script.title, part)
        parts.append(part)
        audios.append(audio)
        clips.append(clip)
        lengths.append(seconds)
    concat(parts, work / "video.mp4")
    shutil.move(work / "video.mp4", out_dir / "video.mp4")
    outputs = [out_dir / "video.mp4"]
    # A Short is cut at 59 s, so choose by real audio length: the AI's picks that fit, topped up to 2 from the shortest sections.
    shorts = [n for n in script.shorts if lengths[n] <= MAX_SHORT_SECONDS]
    for n in sorted(range(len(lengths)), key=lengths.__getitem__):
        if len(shorts) >= 2 or lengths[n] > MAX_SHORT_SECONDS:
            break
        if n not in shorts:
            shorts.append(n)
    for n in shorts:
        clip = clips[n]
        short = work / f"short_{n}.mp4"
        render_section(
            audios[n], clip.path if clip else None, script.sections[n].narration, script.title, short, vertical=True
        )
        shutil.move(short, out_dir / short.name)
        outputs.append(out_dir / short.name)
    for output in outputs:
        issues += check_media(output)
    write_package(out_dir, script, sources, clips, issues, llm.calls)
    if not issues:
        shutil.rmtree(work)
    return out_dir, issues
