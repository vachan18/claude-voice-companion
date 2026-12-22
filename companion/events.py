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
# Only the push command itself, not `git stash push` or a commit message about a push.
PUSH_COMMAND = re.compile(
    r"""\bgit(?:\.exe)?["']?(?:\s+-[cC]\s+(?:"[^"]*"|'[^']*'|[^\s"'])+|\s+-(?![cC]\s)[\w-]+(?:=\S+)?)*\s+(?:subtree\s+)?push\b([^|;&\n]*)"""
)
DRY_RUN = re.compile(r"\s(--dry-run|-n)\b")
DELETING = re.compile(r"\s(--delete|-d)\b")
# The lines git prints for a branch or tag: updated, force-updated or new; refused.
# Git can translate the words in the brackets, so only the signs count.
PUSHED = re.compile(r"^\s*(?:\+?\s*[0-9a-f]+\.{2,3}([0-9a-f]+)|\*\s+\[[^\]]+\])\s+(\S+)\s+->\s+(\S+)")
REFUSED = re.compile(r"^\s*!\s+\[")
# The two places where git prints the address. Other programs also print lines that start with "To ".
TARGET = re.compile(r"^To ([^\s:/\\]*[:/\\]\S+)\s*$")
NOT_PUSHED = re.compile(r"^error: failed to push some refs(?: to '([^']+)')?")
LEADING_CD = re.compile(r"""\s*cd\s+("[^"$`]+"|'[^']+'|(?:\\ |[^\s"'$`;&|])+)\s*(?:&&|;|\n)""")
SAME_DIALOG = 20  # Seconds in which a permission notification can belong to a question.


def project_folder(cwd: str) -> str:
    """The repository that a folder is in, so that work in `my-app/src` is called "my-app"; else the folder."""
    folder, home = Path(cwd), Path(os.path.expanduser("~"))
    for place in (folder, *folder.parents) if folder.is_absolute() else ():
        if place == home:  # Some people keep their settings in a repository there.
            break
        if os.path.exists(place / ".git"):  # A folder, or a file in a worktree.
            return str(place)
    return cwd


def _project(payload: dict) -> str:
    parts = [part for part in re.split(r"[\\/]+", project_folder(str(payload.get("cwd") or ""))) if part]
    name = parts[-1] if parts else ""
    # macOS "say" treats [[...]] as commands, so brackets go too.
    name = "".join(char if char.isprintable() and char not in "[]" else " " for char in name)
    return " ".join(name.split())[:60] or "your project"


def _push_output(payload: dict) -> Optional[str]:
    """What a `git push` command printed, or None if this was not one."""
    tool_input = payload.get("tool_input")
    if payload.get("tool_name") not in SHELL_TOOLS or not isinstance(tool_input, dict):
        return None
    pushes = PUSH_COMMAND.finditer(str(tool_input.get("command") or ""))
    if all(DRY_RUN.search(match.group(1)) for match in pushes):  # Also when there are none.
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


def _git(cwd: str, *arguments: str) -> str:
    """What git printed, or nothing if it failed."""
    git = shutil.which("git")
    try:
        answer = config.run([git, *arguments], cwd) if git and cwd else None
        return answer.stdout.decode("utf-8").strip() if answer and answer.returncode == 0 else ""
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return ""


def _repository(url: str) -> list:
    """The owner and name at the end of a repository's address."""
    parts = [part for part in re.split(r"[\\/:]+", url.lower()) if part][-2:]
    return parts[:-1] + [re.sub(r"\.git$", "", part) for part in parts[-1:]]


def remotes_of(cwd: str) -> dict:
    """The names and push addresses of the project's remotes."""
    lines = [line.split("\t") for line in _git(cwd, "remote", "-v").splitlines() if line.endswith(" (push)")]
    return {name: address[:-len(" (push)")] for name, address in lines}


def _recorded_push(payload: dict, cwd: str, now: float) -> Optional[dict]:
    """The push of the current branch that git recorded while the command ran, if any.

    This finds `git push -q`, which prints nothing, and pushes whose output was filtered.
    """
    duration = payload.get("duration_ms")
    since = now - (duration / 1000 + 5 if isinstance(duration, (int, float)) else 120)
    branch = _git(cwd, "symbolic-ref", "--short", "HEAD")
    for name, url in (remotes_of(cwd) if branch else {}).items():
        # The project's own git settings must not make this check signatures, which starts a program.
        entry = _git(cwd, "reflog", "show", "-1", "--no-show-signature", "--date=unix", "--format=%H %gd %gs",
                     f"refs/remotes/{name}/{branch}", "--")
        found = re.match(r"(\w+) .*@\{(\d+)\} update by push", entry)
        if found and int(found.group(2)) >= since:
            return {"failed": False, "cwd": cwd, "commit": found.group(1), "ref": branch, "url": url}
    return None


def _shown_push(cwd: str, commit: str, source: str, ref: str, url: str) -> dict:
    """A push that git printed. It belongs to another project if this one does not know it."""
    remotes = [(name, known) for name, known in remotes_of(cwd).items() if not url or _repository(known) == _repository(url)]
    places = [(f"refs/remotes/{name}/{ref}", known) for name, known in remotes]
    first = remotes[0][1] if remotes else ""
    if remotes:  # A tag, or a branch without a remote copy, as in a shallow clone.
        places += [(f"refs/tags/{ref}", first), ("HEAD" if source == "HEAD" else f"refs/heads/{source}", first)]
    if commit:
        places.append((commit, first))
    for place, known in places:
        # A tag can have an ID of its own, which is the one that git prints.
        printed, _, full = _git(cwd, "rev-parse", place, place + "^{commit}").partition("\n")
        if full and printed.startswith(commit):
            return {"failed": False, "cwd": cwd, "commit": full.strip(), "ref": ref, "url": url or known}
    return {"failed": False, "cwd": "".join(_repository(url)[-1:]), "commit": "", "ref": ref, "url": url}


def push(payload: dict, now: float) -> Optional[dict]:
    """The push that this command made, or None.

    `failed` tells how it ended and `cwd` names the project. A completed push also has the
    `commit`, the `ref` it went to and the `url` of the repository; `commit` is empty if it is not known.
    """
    output = _push_output(payload)
    if output is None:
        return None
    cwd = str(payload.get("cwd") or "")
    pushed, failed, fetching, url = None, False, False, ""
    for line in output.splitlines():
        # A fetch prints the same kind of lines, but under "From" instead of "To".
        target = TARGET.match(line)
        if target or line.startswith("From "):
            fetching, url = not target, target.group(1) if target else ""
        match, refused = None if fetching else PUSHED.match(line), NOT_PUSHED.match(line)
        if match:
            pushed, failed = pushed or (match.group(1) or "", match.group(2), match.group(3), url), False
        elif refused or (not fetching and REFUSED.match(line)):
            failed = True  # Unless a later attempt succeeds.
            url = refused and refused.group(1) or url
    if failed:
        here = not url or _repository(url) in map(_repository, remotes_of(cwd).values())
        return {"failed": True, "cwd": cwd if here else "".join(_repository(url)[-1:])}
    if pushed:
        return _shown_push(cwd, *pushed)
    commands = PUSH_COMMAND.finditer(str(payload["tool_input"]["command"]))
    if "Everything up-to-date" in output or all(DELETING.search(match.group(1)) for match in commands):
        return None
    return _recorded_push(payload, cwd, now)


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
    config.delete_old(path.parent.iterdir(), now)
    return seconds


def _message(payload: dict, settings: dict, home: Path, now: float, pushed: Optional[dict]):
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
            config.log(home, "Notification: silent, it belongs to a question")
    if event == "UserPromptSubmit":
        _turn_seconds(payload, home, now)
    elif event == "Stop":
        seconds = _turn_seconds(payload, home, now)
        if seconds is None or seconds >= settings["min_turn_seconds"]:
            tasks = payload.get("background_tasks")  # Holds only tasks that are still running.
            if isinstance(tasks, list) and tasks:
                return "finished", "Claude finished in", ", but background work is still running."
            return "finished", "Claude finished in"
        config.log(home, "Stop: silent, the turn was shorter than min_turn_seconds")
    elif event == "StopFailure":
        if payload.get("error") == "rate_limit":
            return "error", "Claude hit a rate limit in"
        return "error", "Claude stopped with an error in"
    elif pushed:
        return "push", "git push failed in" if pushed["failed"] else "code pushed from"
    return None


def address(words: str, settings: dict) -> str:
    """The words after the user's name, or with a capital letter if there is no name."""
    name = " ".join(settings["name"].replace("[", " ").replace("]", " ").split())
    return f"{name}, {words}" if name else words[0].upper() + words[1:]


def phrase(words: str, payload: dict, settings: dict, ending: str = ".") -> str:
    return f"{address(words, settings)} {_project(payload)}{ending}"


def sentence(payload: dict, settings: dict, home: Path, now: float, pushed: Optional[dict] = None) -> Optional[str]:
    """The announcement for an event, or None. `pushed` is the result of push()."""
    message = _message(payload, settings, home, now, pushed)
    if not message:
        return None
    if not settings["enabled"] or not settings["announce"][message[0]]:
        what = f'"{message[0]}" is' if settings["enabled"] else "all announcements are"
        config.log(home, f"{payload['hook_event_name']}: silent, {what} switched off")
        return None
    return phrase(message[1], pushed or payload, settings, *message[2:])
