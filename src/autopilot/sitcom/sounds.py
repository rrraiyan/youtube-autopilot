"""The few sounds of an episode, made here from tones and noise so there is nothing to download or license: the door when
people come and go, the phone's ding, and the script's own "sting", "boing" or "crickets" after a joke."""
import numpy as np

LEVEL = 0.22  # of full scale: clear, but under the voices


def _soft(x: np.ndarray, n: int) -> np.ndarray:
    return np.convolve(x, np.ones(n) / n, "same")


def make(name: str, rate: int) -> np.ndarray:
    """One sound as samples from -1 to 1."""
    length = {"door": 0.45, "ding": 0.7, "sting": 0.9, "boing": 0.6, "crickets": 1.4}[name]
    t = np.arange(round(length * rate)) / rate
    if name == "door":  # the latch, then the thud
        noise = _soft(np.random.default_rng(1).standard_normal(t.size), 12)
        x = noise * np.exp(-t * 90) * 0.8
        late = np.maximum(t - 0.12, 0)
        x += (t > 0.12) * (np.sin(2 * np.pi * 85 * late) + noise * 1.5) * np.exp(-late * 22)
    elif name == "ding":
        x = np.sin(2 * np.pi * 1320 * t) * np.exp(-t * 7) + (t > 0.12) * np.sin(2 * np.pi * 1760 * t) * np.exp(-np.maximum(t - 0.12, 0) * 7)
    elif name == "sting":  # dun, dun
        x = sum((t > a) * np.exp(-np.maximum(t - a, 0) * 6) * sum(np.sin(2 * np.pi * f * k * t) / k for k in (1, 2, 3))
                for a, f in ((0, 196), (0.28, 139)))
    elif name == "boing":
        x = np.sin(2 * np.pi * (180 * t + 160 * t**2) + 5 * np.sin(2 * np.pi * 14 * t) * np.exp(-t * 4)) * np.exp(-t * 5)
    else:  # crickets
        x = np.sin(2 * np.pi * 4300 * t) * (np.sin(2 * np.pi * 28 * t) > 0) * ((t % 0.7) < 0.32) * 0.35
        return _soft(x, 4)
    return x / np.abs(x).max()


def when(lines: list) -> list[tuple[str, float]]:
    """Which sound starts at which second."""
    out = []
    for ln in lines:
        after = ln.end + 0.15
        out += [("door", max(0.0, ln.start - 0.25))] if ln.moves[0] else []
        out += [("ding", after)] if "phone" in ln.show else []
        out += [("door", after)] if ln.moves[1] else []
        out += [(ln.sound, after)] if ln.sound else []
    return out


def add(pcm: np.ndarray, rate: int, lines: list) -> bool:
    """Mixes the sounds into 16-bit samples in place, and muffles a voice from behind the door. False: nothing to do."""
    todo = when(lines)
    for ln in lines:
        if ln.offscreen:
            a, b = round(ln.start * rate), round(ln.end * rate)
            pcm[a:b] = _soft(pcm[a:b], max(1, rate // 3000)) * 0.8
    for name, at in todo:
        x, a = make(name, rate) * LEVEL * 32767, round(at * rate)
        x = x[: max(0, len(pcm) - a)]
        pcm[a: a + x.size] += x
    return bool(todo) or any(ln.offscreen for ln in lines)
