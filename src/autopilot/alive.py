"""Is a run still alive? Each run holds a lock on out/<run>/.running for as long as its process lives; the operating system
lets go of it when the process ends for any reason (finished, crashed, PC switched off), so a lock nobody holds means
the run is not running, whatever its last status on the dashboard says."""
import os
import sys
from pathlib import Path

_held: dict[Path, object] = {}


def _lock(f) -> None:
    f.seek(0)
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(f) -> None:
    f.seek(0)
    if sys.platform == "win32":
        import msvcrt
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


def hold(path) -> bool:
    """Takes the lock for the life of this process. False when another live process holds it."""
    path = Path(path).resolve()
    if path in _held:
        return True
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, "a+", encoding="utf-8")
    try:
        _lock(f)
    except OSError:
        f.close()
        return False
    f.write(f"{os.getpid()}\n")
    f.flush()
    _held[path] = f
    return True


def release(path) -> None:
    f = _held.pop(Path(path).resolve(), None)
    if f:
        _unlock(f)
        f.close()


def is_held(path) -> bool:
    path = Path(path)
    if not path.exists():
        return False
    if path.resolve() in _held:
        return True
    with open(path, "a+", encoding="utf-8") as f:
        try:
            _lock(f)
        except OSError:
            return True
        _unlock(f)
        return False


def marker(out) -> Path:
    return Path(out) / ".running"
