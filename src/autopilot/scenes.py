"""Data scenes: one short clip per data beat (models.BEAT_TYPES), drawn over a darkened background picture."""
from pathlib import Path


def render(beat: dict, background: Path, size: tuple[int, int], out: Path) -> Path:
    """The clip for one data beat, written at `out`, or the picture to show in its place."""
    # shortcut: draws nothing yet and returns the background picture; Lane D replaces this with the five scene types
    return background
