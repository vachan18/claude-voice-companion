"""Turn a Claude Code hook event into a sentence, or nothing."""
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Optional

import config

SHELL_TOOLS = ("Bash", "PowerShell")
PUSH_COMMAND = re.compile(r"\bgit\b[^|;&\n]*\bpush\b([^|;&\n]*)")
DRY_RUN = re.compile(r"\s(--dry-run|-n)\b")
# The lines git prints for a new, updated or force-updated branch or tag.
PUSHED = re.compile(
    r"^\s*(?:[0-9a-f]+\.\.[0-9a-f]+|\+\s*[0-9a-f]+\.\.\.[0-9a-f]+|\*\s+\[new [^\]]+\])\s+(\S+)\s+->\s+\S+"
)
FAILED = re.compile(r"^\s*!\s+\[(?:remote )?rejected\]|^error: failed to push some refs", re.M)
LEADING_CD = re.compile(r"""\s*cd\s+("[^"$`]+"|'[^']+'|(?:\\ |[^\s"'$`;&|])+)\s*(?:&&|;|\n)""")
DAY = 86400
SAME_DIALOG = 20  # Seconds in which a permission notification can belong to a question.


def _project(payload: dict) -> str:
    parts = [part for part in re.split(r"[\\/]+", str(payload.get("cwd") or "")) if part]
    name = parts[-1] if parts else ""
    # macOS "say" treats [[...]] as commands, so brackets go too.
    name = "".join(char if char.isprintable() and char not in "[]" else " " for char in name)
    return " ".join(name.split())[:60] or "your project"


def _push_output(payload: dict) -> Optional[str]:
    """What a `git push` command printed, or None if this was not one."""
    tool_input = payload.get("tool_input")
    if payload.get("tool_name") not in SHELL_TOOLS or not isinstance(tool_input, dict):
        return None
    match = PUSH_COMMAND.search(str(tool_input.get("command") or ""))
    if not match or DRY_RUN.search(match.group(1)):
        return None
    response = payload.get("tool_response")
    if isinstance(response, dict):
        response = f"{response.get('stdout') or ''}\n{response.get('stderr') or ''}"
    return f"{response or ''}\n{payload.get('error') or ''}"


def located(payload: dict) -> dict:
    """The same event, placed in the folder that a leading `cd` moved the command to."""
    tool_input = payload.get("tool_input")
    match = LEADING_CD.match(str(tool_input.get("command") or "")) if isinstance(tool_input, dict) else None
    if not match:
        return payload
    target = match.group(1).strip("\"'").replace("\\ ", " ")
    if os.name == "nt":  # Git Bash writes C:\\work as /c/work.
        target = re.sub(r"^/([a-zA-Z])(?=/|$)", r"\1:", target)
    folder = os.path.normpath(os.path.join(str(payload.get("cwd") or ""), os.path.expanduser(target)))
    return {**payload, "cwd": folder} if os.path.isdir(folder) else payload


def _recorded_push(payload: dict, now: float) -> Optional[str]:
    """The current branch, if git recorded a push of it while the command ran.

    This finds `git push -q`, which prints nothing, and pushes whose output was filtered.
    """
    git, cwd = shutil.which("git"), str(payload.get("cwd") or "")
    duration = payload.get("duration_ms")
    since = now - (duration / 1000 + 5 if isinstance(duration, (int, float)) else 120)
    try:
        if not git or not cwd:
            return None
        branch = config.run([git, "symbolic-ref", "--short", "HEAD"], cwd).stdout.decode("utf-8").strip()
        if not branch:
            return None
        copies = config.run([git, "for-each-ref", "--format=%(refname)", "refs/remotes/*/" + branch], cwd)
        for ref in copies.stdout.decode("utf-8").split():
            entry = config.run([git, "reflog", "show", "-1", "--date=unix", "--format=%gd %gs", ref], cwd)
            found = re.search(r"@\{(\d+)\} update by push", entry.stdout.decode("utf-8"))
            if found and int(found.group(1)) >= since:
                return branch
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return None


def pushed_ref(payload: dict, now: float) -> Optional[str]:
    """The local branch or tag that a completed push sent, or None."""
    output = _push_output(payload)
    if output is None or FAILED.search(output):
        return None
    fetching = False
    for line in output.splitlines():
        # A fetch prints the same kind of lines, but under "From" instead of "To".
        if line.startswith(("From ", "To ")):
            fetching = line.startswith("From ")
        match = PUSHED.match(line)
        if match and not fetching:
            return match.group(1)
    return None if "Everything up-to-date" in output else _recorded_push(payload, now)


def _session_file(payload: dict, home: Path) -> Path:
    folder = home / "sessions"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / hashlib.sha256(str(payload.get("session_id")).encode()).hexdigest()[:16]


def _seconds_since(path: Path, now: float) -> Optional[float]:
    try:
        return now - float(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _question_file(payload: dict, home: Path) -> Path:
    path = _session_file(payload, home)
    return path.with_name(path.name + "-question")


def _forget_question(payload: dict, home: Path) -> None:
    try:
        _question_file(payload, home).unlink()
    except OSError:
        pass


def _turn_seconds(payload: dict, home: Path, now: float) -> Optional[float]:
    """Seconds since this session's last prompt or stop, or None. Restarts the count.

    Counting from the last stop keeps quiet when another plugin's Stop hook makes Claude
    continue briefly and stop again.
    """
    path = _session_file(payload, home)
    seconds = _seconds_since(path, now)
    path.write_text(str(now), encoding="utf-8")
    for other in path.parent.iterdir():
        try:
            if now - other.stat().st_mtime > DAY:
                other.unlink()
        except OSError:
            pass
    return seconds


def _message(payload: dict, settings: dict, home: Path, now: float):
    """Return the announcement's switch, its words and any special ending, or None."""
    event = payload.get("hook_event_name")
    asking = payload.get("tool_name") == "AskUserQuestion"
    if asking and event == "PreToolUse":
        _question_file(payload, home).write_text(str(now), encoding="utf-8")
        return "permission", "Claude has a question in"
    if asking or event in ("UserPromptSubmit", "Stop"):  # Answered, so the next permission is a new one.
        _forget_question(payload, home)
    if event == "Notification":
        kind = payload.get("notification_type")
        if kind == "elicitation_dialog":
            return "permission", "Claude has a question in"
        if kind == "permission_prompt":
            asked = _seconds_since(_question_file(payload, home), now)
            if asked is None or not 0 <= asked <= SAME_DIALOG:
                return "permission", "permission needed in"
    if event == "UserPromptSubmit":
        _turn_seconds(payload, home, now)
    elif event == "Stop":
        seconds = _turn_seconds(payload, home, now)
        if seconds is None or seconds >= settings["min_turn_seconds"]:
            tasks = payload.get("background_tasks")  # Holds only tasks that are still running.
            if isinstance(tasks, list) and tasks:
                return "finished", "Claude finished in", ", but background work is still running."
            return "finished", "Claude finished in"
    elif event == "StopFailure":
        if payload.get("error") == "rate_limit":
            return "error", "Claude hit a rate limit in"
        return "error", "Claude stopped with an error in"
    elif event in ("PostToolUse", "PostToolUseFailure"):
        if pushed_ref(payload, now):
            return "push", "code pushed from"
        if FAILED.search(_push_output(payload) or ""):
            return "push", "git push failed in"
    return None


def phrase(words: str, payload: dict, settings: dict, ending: str = ".") -> str:
    name = " ".join(settings["name"].replace("[", " ").replace("]", " ").split())
    text = f"{name}, {words}" if name else words[0].upper() + words[1:]
    return f"{text} {_project(payload)}{ending}"


def sentence(payload: dict, settings: dict, home: Path, now: float) -> Optional[str]:
    message = _message(payload, settings, home, now)
    if not message or not settings["enabled"] or not settings["announce"][message[0]]:
        return None
    return phrase(message[1], payload, settings, *message[2:])
