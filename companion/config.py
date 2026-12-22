"""Settings and log. Nothing here depends on the operating system."""
import copy
import json
import subprocess
import sys
import time
from pathlib import Path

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


def log(home: Path, text: str) -> None:
    """Add a line to the log. Never pass prompts, commands or replies to this."""
    try:
        home.mkdir(parents=True, exist_ok=True)
        path = home / "companion.log"
        lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
        lines.append(time.strftime("%Y-%m-%d %H:%M:%S ") + text)
        path.write_text("\n".join(lines[-LOG_LINES:]) + "\n", encoding="utf-8")
    except (OSError, UnicodeError):
        pass


def _valid(key, value) -> bool:
    default = DEFAULTS[key]
    if key == "min_turn_seconds":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if key == "speed":
        return value in SPEEDS
    return isinstance(value, type(default))


def read(home: Path):
    """Return the settings and a description of any problem, or None."""
    settings = copy.deepcopy(DEFAULTS)
    path = home / "config.json"
    try:
        # utf-8-sig also accepts the marker that Windows PowerShell adds.
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return settings, None
    except (OSError, ValueError) as error:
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
