"""Speak with the voice built into macOS or Windows, one message at a time."""
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import config

MAX_WAIT = 60  # Seconds to wait for other messages. Older news is not worth hearing.
MAX_SPEECH = 30

SAY = "/usr/bin/say"
SAY_RATE = {"slow": "140", "normal": "180", "fast": "230"}

POWERSHELL = os.path.join(
    os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
)
WINDOWS_RATE = {"slow": -3, "normal": 0, "fast": 3}
# Everything that varies arrives as JSON on standard input, so it can never run as code.
WINDOWS_SPEAK = """
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($data.voice) { try { $voice.SelectVoice($data.voice) } catch { 'unknown voice' } }
$voice.Rate = $data.rate
if ($data.output) { $voice.SetOutputToWaveFile($data.output) }
$voice.Speak($data.text)
$voice.Dispose()
"""
WINDOWS_VOICES = """
Add-Type -AssemblyName System.Speech
[Console]::OutputEncoding = [Text.Encoding]::UTF8
(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |
    Where-Object Enabled | ForEach-Object { $_.VoiceInfo.Name }
"""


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


def _powershell(script: str, data: str = "") -> subprocess.CompletedProcess:
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script],
        input=data.encode("ascii"), capture_output=True, timeout=MAX_SPEECH, creationflags=config.NO_WINDOW,
    )


def voices() -> list:
    if sys.platform == "darwin":
        found = subprocess.run([SAY, "-v", "?"], capture_output=True, timeout=MAX_SPEECH)
        # Lines look like: "Samantha            en_US    # Hello! My name is Samantha."
        matches = (re.match(r"(.+?)\s+[a-z]{2,3}[_-]\w+\s+#", line) for line in found.stdout.decode("utf-8").splitlines())
        return [match.group(1) for match in matches if match]
    return _powershell(WINDOWS_VOICES).stdout.decode("utf-8-sig").split("\r\n")[:-1]


def _speak_macos(text: str, settings: dict, home: Path, output: Optional[Path]) -> bool:
    command = [SAY, "-r", SAY_RATE[settings["speed"]]]
    if settings["voice"]:
        if settings["voice"] in voices():
            command += ["-v", settings["voice"]]
        else:
            config.log(home, "unknown voice, using the default")
    if output:
        command += ["-o", str(output)]
    result = subprocess.run(command + ["-f", "-"], input=text.encode("utf-8"), capture_output=True, timeout=MAX_SPEECH)
    return result.returncode == 0


def _speak_windows(text: str, settings: dict, home: Path, output: Optional[Path]) -> bool:
    result = _powershell(WINDOWS_SPEAK, json.dumps({
        "text": text,
        "voice": settings["voice"],
        "rate": WINDOWS_RATE[settings["speed"]],
        "output": str(output) if output else "",
    }))
    if b"unknown voice" in result.stdout:
        config.log(home, "unknown voice, using the default")
    return result.returncode == 0


def speak(text: str, settings: dict, home: Path, output: Optional[Path] = None) -> bool:
    """Speak, or write an audio file if `output` is given. Returns whether it worked."""
    engine = {"darwin": _speak_macos, "win32": _speak_windows}.get(sys.platform)
    if not engine:
        config.log(home, "this operating system is not supported")
        return False
    with turn(home, MAX_WAIT) as mine:
        if not mine:
            config.log(home, "message dropped: others were speaking for too long")
            return False
        try:
            worked = engine(text, settings, home, output)
        except (OSError, subprocess.SubprocessError) as error:
            config.log(home, f"speech failed: {type(error).__name__}")
            return False
        if not worked:
            config.log(home, "speech failed: the voice program reported an error")
        return worked
