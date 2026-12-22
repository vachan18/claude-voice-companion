"""Follow GitHub Actions for a pushed commit in a background process, and say the result."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Optional

import config
import events
import speech

INTERVAL = 15  # Seconds between checks.
MAX_EMPTY = 9  # Checks before deciding that the project has no Actions: 2 minutes.
MAX_CHECKS = 240  # One hour.
MAX_ERRORS = 20  # In a row: 5 minutes, enough for a short loss of the network.
HERE = str(Path(__file__).resolve().parent)  # Always exists, unlike the folder that was pushed from.
FAILURES = ("failure", "timed_out", "startup_failure", "action_required")
WORDS = {
    "passed": "CI passed in",
    "failed": "CI failed in",
    "cancelled": "CI was cancelled in",
    "unknown": "I could not get the CI result for",
}


_run = config.run


def signed_in(gh: str, host: str = "github.com") -> bool:
    return _run([gh, "auth", "token", "--hostname", host], HERE).returncode == 0


def repository(url: str) -> Optional[str]:
    """The HOST/OWNER/NAME of a GitHub address, or None if it is somewhere else."""
    match = re.match(r"(?:[\w+]+://)?(?:[^@/]+@)?([^:/]+)(?::\d+)?[:/]+([^/]+/[^/]+?)(?:\.git)?/?$", url)
    if not match or "github" not in match.group(1).lower():
        return None
    host = match.group(1).lower()
    # Another name for GitHub in the user's SSH settings, such as github.com-work, or its second SSH address.
    if "." not in host or re.search(r"(^|[.-])github\.com(-|$)", host):
        host = "github.com"
    return f"{host}/{match.group(2)}"


def start(pushed: dict, home: Path) -> None:
    """Follow a push that events.push() found."""
    where = repository(pushed["url"])
    if not where or not pushed["commit"]:
        config.log(home, "CI result skipped: not on GitHub, or pushed from another project")
        return
    gh = shutil.which("gh")
    if not gh or not signed_in(gh, where.split("/")[0]):
        config.log(home, "CI result skipped: GitHub CLI is missing or signed out")
        return
    # After a push to a fork, the pull request's checks run in the original repository.
    known = {repository(url) for url in events.remotes_of(pushed["cwd"]).values()} - {None, where}
    others = sorted(other for other in known if other.split("/")[0] == where.split("/")[0])
    config.background(["watch", events.project_folder(pushed["cwd"]), pushed["commit"], pushed["ref"], where, *others], home)


def _list(gh: str, ref: str, where: str, *options: str) -> Optional[list]:
    """The workflow runs on this branch or tag, newest first, or None if GitHub could not be asked."""
    try:
        answer = _run([gh, "run", "list", f"--repo={where}", f"--branch={ref}", *options], HERE)
        return json.loads(answer.stdout) if answer.returncode == 0 else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def runs(gh: str, sha: str, ref: str, where: str, *filters: str) -> Optional[list]:
    """The workflow runs for a commit on this branch or tag, or None if GitHub could not be asked.

    The same commit can have older runs on another branch. Those are not the result of this push.
    """
    return _list(gh, ref, where, f"--commit={sha}", "--limit=100", "--json=status,conclusion", *filters)


def _replaced(gh: str, sha: str, ref: str, where: str, others: tuple) -> bool:
    """Whether a newer push has runs on this branch. GitHub can cancel the older ones because of it."""
    newest = [_list(gh, ref, where, "--limit=1", "--json=headSha")]
    newest += [_list(gh, ref, other, "--limit=1", "--json=headSha", "--event=pull_request") for other in others]
    return any(found and found[0]["headSha"] != sha for found in newest)


def _checks(gh: str, sha: str, ref: str, where: str, others: tuple):
    while True:
        found = runs(gh, sha, ref, where)
        for other in others if found is not None else ():
            found += runs(gh, sha, ref, other, "--event=pull_request") or []
        yield found
        time.sleep(INTERVAL)


def result(checks: Iterable[Optional[list]]) -> Optional[str]:
    """Return passed, failed, cancelled or unknown, or None if there is nothing to say."""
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
                if "cancelled" in conclusions:
                    return "cancelled"
                if "stale" in conclusions:  # GitHub gave up on it.
                    return "unknown"
                return None if set(conclusions) == {"skipped"} else "passed"
        if number == MAX_CHECKS:
            return "unknown"
    return None


def watch(cwd: str, sha: str, ref: str, where: str, *others: str, home: Path) -> None:
    name = f"ci-{hashlib.sha256(' '.join((sha, ref, where)).encode()).hexdigest()[:16]}.lock"
    try:
        with config.turn(home, 0, name) as mine:
            if not mine:
                return
            gh = shutil.which("gh") or "gh"
            outcome = result(_checks(gh, sha, ref, where, others))
            if outcome == "cancelled" and _replaced(gh, sha, ref, where, others):
                outcome = None
            config.log(home, f"CI: {outcome or 'nothing to announce'}")
            settings = config.load(home)
            if outcome and settings["enabled"] and settings["announce"]["ci"]:
                speech.speak(events.phrase(WORDS[outcome], {"cwd": cwd}, settings), settings, home)
        os.unlink(home / name)
        config.delete_old(home.glob("ci-*.lock"), time.time())  # Of watchers that were stopped.
    except Exception as error:
        config.log(home, f"CI watcher error: {type(error).__name__}")
