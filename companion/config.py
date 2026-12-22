"""Settings, log, locks and starting other programs."""
import copy
import json
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

DEFAULTS = {
    "enabled": True,
    "name": "",
    "voice": "",
    "speed": "normal",
    "min_turn_seconds": 30,
    "announce": {"permission": True, "finished": True, "error": True, "push": True, "ci": True, "update": True},
}
SPEEDS = ("slow", "normal", "fast")
LOG_LINES = 200
DAY = 86400
MAX_MUTE = DAY  # Seconds. Nobody should wonder days later why it is silent.

# Stops Windows from flashing a console window. The flag does not exist on macOS.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(command: list, cwd: str) -> subprocess.CompletedProcess:
    """Run git or gh without a shell, a window or a prompt."""
    return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                          creationflags=NO_WINDOW)


def background(arguments: list, home: Path) -> None:
    """Start this program again so that it outlives the hook."""
    command = [sys.executable, str(Path(__file__).resolve().parent), *arguments]
    options = {"cwd": str(home), "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if sys.platform != "win32":
        subprocess.Popen(command, start_new_session=True, **options)
        return
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen(command, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options)
    except OSError:  # The terminal or editor does not allow leaving its process group.
        subprocess.Popen(command, creationflags=flags, **options)


def _try_lock(file) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


@contextmanager
def turn(home: Path, wait: float, name: str = "speech.lock"):
    """Hold a lock shared by all sessions. Yields False if it stayed busy for `wait` seconds.

    Closing the file, or the process ending in any way, releases the lock.
    """
    home.mkdir(parents=True, exist_ok=True)
    give_up = time.monotonic() + wait
    with open(home / name, "a+b") as file:
        mine = _try_lock(file)
        while not mine and time.monotonic() < give_up:
            time.sleep(0.1)
            mine = _try_lock(file)
        yield mine


def log(home: Path, text: str) -> None:
    """Add a line to the log. Never pass prompts, commands or replies to this."""
    try:
        with turn(home, 2, "log.lock") as mine:
            if not mine:
                return
            path = home / "companion.log"
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.exists() else []
            lines.append(time.strftime("%Y-%m-%d %H:%M:%S ") + text)
            path.write_text("\n".join(lines[-LOG_LINES:]) + "\n", encoding="utf-8")
    except (OSError, UnicodeError):
        pass


def delete_old(paths: Iterable[Path], now: float) -> None:
    """Delete the files that nobody has changed for a day."""
    for path in paths:
        try:
            if now - path.stat().st_mtime > DAY:
                path.unlink()
        except OSError:
            pass


def mute(home: Path, until: Optional[float]) -> None:
    """Silence all sessions until this time, or stop doing so."""
    home.mkdir(parents=True, exist_ok=True)
    (home / "muted-until").write_text(str(until or 0), encoding="utf-8")


def muted_until(home: Path, now: float) -> Optional[float]:
    try:
        until = float((home / "muted-until").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return until if 0 < until - now <= MAX_MUTE else None


def _valid(key, value) -> bool:
    default = DEFAULTS[key]
    if key == "min_turn_seconds":
        return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")
    if key == "speed":
        return value in SPEEDS
    return isinstance(value, type(default))


def read(home: Path):
    """Return the settings and a description of any problem, or None."""
    settings = copy.deepcopy(DEFAULTS)
    path = home / "config.json"
    try:
        # utf-8-sig also accepts the marker that Windows PowerShell adds.
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
    except FileNotFoundError:
        return settings, None
    except OSError as error:
        return settings, f"config.json could not be read ({type(error).__name__}); using the defaults"
    except ValueError as error:
        # A typing mistake elsewhere in the file must not turn speech back on.
        settings["enabled"] = not re.search(rb'"enabled"\s*:\s*false', raw)
        return settings, f"config.json could not be read ({type(error).__name__}); using the defaults"
    if not isinstance(data, dict):
        return settings, "config.json must hold a JSON object; using the defaults"
    bad = []
    for key, value in data.items():
        if key not in DEFAULTS:
            bad.append(key)
        elif not _valid(key, value):
            bad.append(key)
        elif key == "announce":
            for name, on in value.items():
                if name in settings["announce"] and isinstance(on, bool):
                    settings["announce"][name] = on
                else:
                    bad.append(name)
        else:
            settings[key] = value
    return settings, f"config.json: ignored {', '.join(bad)}" if bad else None


def load(home: Path) -> dict:
    settings, problem = read(home)
    if problem:
        log(home, problem)
    return settings
