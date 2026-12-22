"""Claude Voice Companion. Commands: hook, test [voice], voices, mute [minutes | off]."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import ci
import config
import events
import speech
import updates


def home_folder() -> Path:
    return Path(os.environ.get("VOICE_COMPANION_HOME") or Path.home() / ".claude" / "voice-companion")


def hook(raw: bytes, home: Path) -> None:
    """Handle one event. Prints nothing and never fails, so it cannot disturb Claude Code."""
    try:
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            config.log(home, "ignored a hook with unreadable input")
            return
        settings = config.load(home)
        payload, now = events.located(payload), time.time()
        pushed = events.push(payload, now)  # Before speaking, which takes time in which a branch can move.
        text = events.sentence(payload, settings, home, now, pushed)
        if text:
            worked = speech.speak(text, settings, home)
            config.log(home, f"{payload['hook_event_name']}: {'spoken' if worked else 'not spoken'}")
        if pushed and not pushed["failed"] and settings["enabled"] and settings["announce"]["ci"]:
            ci.start(pushed, home)
    except Exception as error:
        config.log(home, f"internal error: {type(error).__name__}")


def update(home: Path) -> None:
    """At session start, show a message if a newer version exists. Prints one JSON object or nothing."""
    try:
        text = updates.notice(config.load(home), home, time.time())
        if text:
            print(json.dumps({"systemMessage": text}))
    except Exception as error:
        config.log(home, f"update check error: {type(error).__name__}")


def say_update(version: str, home: Path) -> None:
    settings = config.load(home)
    speech.speak(events.address(f"Voice Companion version {version} is available.", settings), settings, home)


def muted_text(until: float) -> str:
    return f"Muted until {time.strftime('%H:%M', time.localtime(until))}"


def mute(home: Path, length: str) -> int:
    """Silence every session for some minutes, or end that with "off"."""
    if length == "off":
        config.mute(home, None)
        print("Announcements are on again")
        return 0
    if not re.fullmatch("[0-9]{1,4}", length) or not 0 < int(length) * 60 <= config.MAX_MUTE:
        print(f"Give a number of minutes from 1 to {config.MAX_MUTE // 60}, or off")
        return 2
    until = time.time() + int(length) * 60
    config.mute(home, until)
    print(muted_text(until))
    return 0


def check(home: Path, voice: str = "") -> int:
    settings, problem = config.read(home)
    settings["voice"] = voice or settings["voice"]
    print(f"Python:     {platform.python_version()} on {platform.system()}")
    print(f"Settings:   {home / 'config.json'}: {problem or 'OK'}")
    if not settings["enabled"]:
        print("            Announcements are off (\"enabled\": false)")
    muted = config.muted_until(home, time.time())
    if muted:
        print(f"            {muted_text(muted)}. Only this test speaks")
    print(f"Voice:      {settings['voice'] or 'system default'}")
    gh = shutil.which("gh")
    try:
        state = "not found" if not gh else "OK" if ci.signed_in(gh) else "found, but signed out (run: gh auth login)"
    except (OSError, subprocess.SubprocessError):
        state = "found, but it did not answer"
    print(f"GitHub CLI: {state}{'' if state == 'OK' else ', so CI results are not announced'}")
    worked = speech.speak(events.address("voice companion is ready.", settings), settings, home, even_if_muted=True)
    print(f"Speech:     {'OK' if worked else 'failed, see ' + str(home / 'companion.log')}")
    return 0 if worked else 1


def main(arguments: list) -> int:
    home = home_folder().absolute()
    # Windows looks for programs in the current folder first. Do not trust the project's folder.
    os.chdir(Path(__file__).resolve().parent)
    command = arguments[0] if arguments else ""
    if command == "hook":
        hook(sys.stdin.buffer.read(), home)
        return 0
    if command == "test":
        return check(home, " ".join(arguments[1:]))
    if command == "voices":
        print("\n".join(speech.voices()))
        return 0
    if command == "mute":
        return mute(home, " ".join(arguments[1:]) or "60")
    if command == "update":
        update(home)
        return 0
    if command == "say-update" and len(arguments) == 2:  # Started by updates.py, not by people.
        say_update(arguments[1], home)
        return 0
    if command == "watch" and len(arguments) >= 5:  # Started by ci.py, not by people.
        ci.watch(*arguments[1:], home=home)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
