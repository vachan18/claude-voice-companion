"""Follow GitHub Actions for a pushed commit in a background process, and say the result."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Iterable, Optional

import config
import events
import speech

INTERVAL = 15  # Seconds between checks.
MAX_EMPTY = 9  # Checks before deciding that the project has no Actions: 2 minutes.
MAX_CHECKS = 240  # One hour.
MAX_ERRORS = 5
FAILURES = ("failure", "timed_out", "startup_failure", "action_required")
WORDS = {
    "passed": "CI passed in",
    "failed": "CI failed in",
    "cancelled": "CI was cancelled in",
    "unknown": "I could not get the CI result for",
}


def _run(command: list, cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(command, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=20,
                          creationflags=config.NO_WINDOW)


def _signed_in(gh: str, cwd: str) -> bool:
    return _run([gh, "auth", "token"], cwd).returncode == 0


def _background(arguments: list, home: Path) -> None:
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


def start(cwd: str, ref: str, home: Path) -> None:
    gh, git = shutil.which("gh"), shutil.which("git")
    if not gh or not git or not _signed_in(gh, cwd):
        config.log(home, "CI result skipped: GitHub CLI is missing or signed out")
        return
    remotes = _run([git, "config", "--get-regexp", r"^remote\..*\.url$"], cwd).stdout
    found = None if ref.startswith("-") else _run([git, "rev-parse", "--verify", "--quiet", ref + "^{commit}"], cwd)
    if b"github" not in remotes or not found or found.returncode:
        config.log(home, "CI result skipped: no GitHub remote, or the pushed commit was not found")
        return
    home.mkdir(parents=True, exist_ok=True)
    _background(["watch", cwd, found.stdout.decode("ascii").strip()], home)


def runs(gh: str, cwd: str, sha: str) -> Optional[list]:
    """The commit's workflow runs, or None if GitHub could not be asked."""
    try:
        answer = _run([gh, "run", "list", "--commit", sha, "--limit", "100", "--json", "status,conclusion"], cwd)
        return json.loads(answer.stdout) if answer.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _checks(gh: str, cwd: str, sha: str):
    while True:
        yield runs(gh, cwd, sha)
        time.sleep(INTERVAL)


def result(checks: Iterable[Optional[list]]) -> Optional[str]:
    """Return passed, failed, cancelled or unknown, or None if there is nothing to follow."""
    errors = empty = complete = 0
    for number, found in enumerate(checks, 1):
        if found is None:
            errors += 1
            if errors == MAX_ERRORS:
                return "unknown"
        else:
            errors = 0
            conclusions = [run["conclusion"] for run in found if run["status"] == "completed"]
            if any(conclusion in FAILURES for conclusion in conclusions):
                return "failed"
            if not found:
                empty += 1
                if empty == MAX_EMPTY:
                    return None
            # Look twice: another workflow can start just after the first one ends.
            complete = complete + 1 if found and len(conclusions) == len(found) else 0
            if complete == 2:
                return "cancelled" if "cancelled" in conclusions else "passed"
        if number == MAX_CHECKS:
            return "unknown"
    return None


def watch(cwd: str, sha: str, home: Path) -> None:
    name = f"ci-{sha}.lock"
    try:
        with speech.turn(home, 0, name) as mine:
            if not mine:
                return
            outcome = result(_checks(shutil.which("gh") or "gh", cwd, sha))
            config.log(home, f"CI: {outcome or 'no runs found'}")
            settings = config.load(home)
            if outcome and settings["enabled"] and settings["announce"]["ci"]:
                speech.speak(events.phrase(WORDS[outcome], {"cwd": cwd}, settings), settings, home)
        os.unlink(home / name)
    except Exception as error:
        config.log(home, f"CI watcher error: {type(error).__name__}")
