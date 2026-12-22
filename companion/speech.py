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
WINDOWS_RATE = {"slow": (0.8, -3), "normal": (1.0, 0), "fast": (1.3, 3)}  # Newer system, older system.
# Windows has two speech systems. The newer one has more voices; the older one is the fallback.
# Everything that varies arrives as JSON on standard input, so it can never run as code.
WINDOWS_SPEAK = """
$ErrorActionPreference = 'Stop'
$data = [Console]::In.ReadToEnd() | ConvertFrom-Json
$short = $data.voice -replace '^Microsoft ' -replace ' Desktop$'
try {
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $type = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
    $new = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
    if ($short) {
        $found = @($type::AllVoices | Where-Object { ($_.DisplayName -replace '^Microsoft ') -eq $short })
        if (-not $found) { throw 'only the older system may have this voice' }
        $new.Voice = $found[0]
    }
    $new.Options.SpeakingRate = $data.rate[0]
    $asTask = [WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
        $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
        $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
    } | Select-Object -First 1
    $task = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke(
        $null, @($new.SynthesizeTextToStreamAsync($data.text)))
    $audio = New-Object IO.MemoryStream
    [IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result).CopyTo($audio)
} catch { $audio = $null }
if ($audio) {
    if ($data.output) { [IO.File]::WriteAllBytes($data.output, $audio.ToArray()); exit }
    $audio.Position = 0
    (New-Object Media.SoundPlayer $audio).PlaySync()
    exit
}
Add-Type -AssemblyName System.Speech
$old = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($short) {
    $found = @($old.GetInstalledVoices().VoiceInfo.Name | Where-Object {
        ($_ -replace '^Microsoft ' -replace ' Desktop$') -eq $short })
    if ($found) { $old.SelectVoice($found[0]) } else { 'unknown voice' }
}
$old.Rate = $data.rate[1]
if ($data.output) { $old.SetOutputToWaveFile($data.output) }
$old.Speak($data.text)
$old.Dispose()
"""
WINDOWS_VOICES = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$old = (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() |
    Where-Object Enabled | ForEach-Object { $_.VoiceInfo.Name -replace ' Desktop$' }
try {
    $type = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
    $new = $type::AllVoices.DisplayName
} catch { $new = @() }
@($new) + @($old) | Where-Object { $_ } | Sort-Object -Unique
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
