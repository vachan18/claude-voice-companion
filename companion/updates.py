"""Tell the user when a newer version of this plugin has been published."""
import json
import re
import shutil
from pathlib import Path
from typing import Optional

import config

# The version on the main branch is the one that Claude Code installs.
SOURCE = "https://raw.githubusercontent.com/vachan18/claude-voice-companion/main/.claude-plugin/plugin.json"
VERSION = re.compile(r"\d{1,5}\.\d{1,5}\.\d{1,5}")
DAY = 86400


def _version(data) -> Optional[str]:
    """The version in plugin.json data, or None. It is shown and spoken, so only plain numbers pass."""
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and VERSION.fullmatch(version) else None


def installed() -> Optional[str]:
    path = Path(__file__).resolve().parent.parent / ".claude-plugin" / "plugin.json"
    return _version(json.loads(path.read_text(encoding="utf-8")))


def _fetch() -> Optional[str]:
    # curl comes with macOS and Windows. Its time limit also covers a slow or missing network.
    curl = shutil.which("curl")
    if not curl:
        return None
    answer = config.run([curl, "--silent", "--fail", "--max-time", "2", SOURCE], str(Path(__file__).resolve().parent))
    try:
        return _version(json.loads(answer.stdout)) if answer.returncode == 0 else None
    except ValueError:
        return None


def _numbers(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))


def notice(settings: dict, home: Path, now: float) -> Optional[str]:
    """The message to show, or None. Says a new version aloud once, in the background."""
    if not settings["enabled"] or not settings["announce"]["update"]:
        return None
    with config.turn(home, 3, "update.lock") as mine:  # So that sessions starting together say it once.
        return _notice(home, now) if mine else None


def _notice(home: Path, now: float) -> Optional[str]:
    path = home / "update.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        checked, latest, spoken = float(state["checked"]), _version({"version": state["latest"]}), state["spoken"]
    except (OSError, ValueError, KeyError, TypeError):
        checked, latest, spoken = 0.0, None, None

    def save() -> None:
        path.write_text(json.dumps({"checked": checked, "latest": latest, "spoken": spoken}), encoding="utf-8")

    if not 0 <= now - checked <= DAY:
        checked = now
        save()  # First, so that a check that hangs is not repeated in every session.
        latest = _fetch() or latest
        save()
    current = installed()
    if not latest or not current or _numbers(latest) <= _numbers(current):
        return None
    if spoken != latest:
        spoken = latest
        save()
        config.background(["say-update", latest], home)
    return (
        f"Voice Companion {latest} is available (you have {current}). To update, run these in a terminal, "
        "then start a new session:\n"
        "  claude plugin marketplace update voice-companion\n"
        "  claude plugin update voice-companion@voice-companion"
    )
