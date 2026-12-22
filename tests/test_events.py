import copy
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT  # noqa: F401
import config
import events

PUSHED_AT = 1700000000  # A fixed time for git, so a slow computer cannot change the result.
UPDATED = "To https://github.com/o/r.git\n   1a2b3c4..5d6e7f8  main -> main\n"
NEW = "To github.com:o/r.git\n * [new branch]      feat/x -> feat/x\nbranch 'feat/x' set up to track 'origin/feat/x'.\n"
FORCED = "To github.com:o/r.git\n + 1a2b3c4...5d6e7f8 feat/x -> feat/x (forced update)\n"
REJECTED = (
    "To github.com:o/r.git\n ! [rejected]        main -> main (fetch first)\n"
    "error: failed to push some refs to 'github.com:o/r.git'\n"
)


def tool(command, stderr="", event="PostToolUse", name="Bash", **extra):
    payload = {"hook_event_name": event, "tool_name": name, "tool_input": {"command": command}}
    if event == "PostToolUse":
        payload["tool_response"] = {"stdout": "", "stderr": stderr}
    else:
        payload["error"] = "Exit code 1\n" + stderr
    payload.update(extra)
    return payload


class EventsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.settings = copy.deepcopy(config.DEFAULTS)
        self.settings["name"] = "Sam"

    def say(self, payload, now=1000.0):
        payload = {"cwd": "C:\\work\\My App", "session_id": "s1", **payload}
        return events.sentence(payload, self.settings, self.home, now, events.push(payload, now))

    def turn(self, seconds, session="s1", start=1000.0):
        self.assertIsNone(self.say({"hook_event_name": "UserPromptSubmit", "session_id": session}, start))
        return self.say({"hook_event_name": "Stop", "session_id": session}, start + seconds)

    def test_notifications(self):
        def note(kind):
            return self.say({"hook_event_name": "Notification", "notification_type": kind})
        self.assertEqual(note("permission_prompt"), "Sam, permission needed in My App.")
        self.assertEqual(note("elicitation_dialog"), "Sam, Claude has a question in My App.")
        self.assertIsNone(note("idle_prompt"))
        self.assertIsNone(note("auth_success"))

    def test_only_long_turns_are_announced(self):
        self.assertIsNone(self.turn(29))
        self.assertEqual(self.turn(31), "Sam, Claude finished in My App.")

    def test_zero_announces_every_turn(self):
        self.settings["min_turn_seconds"] = 0
        self.assertEqual(self.turn(0), "Sam, Claude finished in My App.")

    def test_unknown_start_is_announced(self):
        self.assertIsNotNone(self.say({"hook_event_name": "Stop"}))

    def test_second_stop_right_after_the_first_is_silent(self):
        self.assertIsNotNone(self.turn(60))
        self.assertIsNone(self.say({"hook_event_name": "Stop", "stop_hook_active": True}, 1065.0))

    def test_sessions_are_timed_separately(self):
        self.say({"hook_event_name": "UserPromptSubmit", "session_id": "a"}, 1000.0)
        self.say({"hook_event_name": "UserPromptSubmit", "session_id": "b"}, 1050.0)
        self.assertIsNotNone(self.say({"hook_event_name": "Stop", "session_id": "a"}, 1060.0))
        self.assertIsNone(self.say({"hook_event_name": "Stop", "session_id": "b"}, 1060.0))

    def ask(self, now=1000.0, **extra):
        return self.say({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
                         "tool_input": {"questions": [{"question": "Secret plan?"}]}, **extra}, now)

    def permission(self, now, **extra):
        return self.say({"hook_event_name": "Notification", "notification_type": "permission_prompt", **extra}, now)

    def test_question_is_announced_without_its_text(self):
        self.assertEqual(self.ask(), "Sam, Claude has a question in My App.")
        self.assertIsNone(self.say({"hook_event_name": "PreToolUse", "tool_name": "Bash"}))

    def test_question_is_not_announced_again_as_a_permission(self):
        self.ask()
        self.assertIsNone(self.permission(1006.0))
        self.assertIsNotNone(self.permission(1006.0, session_id="other"))
        self.assertIsNotNone(self.permission(1021.0))

    def test_permission_right_after_an_answer_is_announced(self):
        for answered in ("PostToolUse", "PostToolUseFailure", "UserPromptSubmit", "Stop"):
            self.ask()
            self.say({"hook_event_name": answered, "tool_name": "AskUserQuestion"}, 1003.0)
            self.assertIsNotNone(self.permission(1010.0), answered)

    def test_clock_moved_back_does_not_hide_permissions(self):
        self.ask(5000.0)
        self.assertIsNotNone(self.permission(1000.0))

    def test_question_does_not_change_the_turn_time(self):
        self.say({"hook_event_name": "UserPromptSubmit"}, 1000.0)
        self.ask(1025.0)
        self.assertIsNotNone(self.say({"hook_event_name": "Stop"}, 1035.0))

    def test_finished_mentions_background_work(self):
        def stop(tasks):
            return self.say({"hook_event_name": "Stop", "session_id": str(tasks), "background_tasks": tasks})
        self.assertEqual(stop([{"id": "1", "type": "shell", "status": "running"}]),
                         "Sam, Claude finished in My App, but background work is still running.")
        for nothing in ([], None, "x"):
            self.assertEqual(stop(nothing), "Sam, Claude finished in My App.")

    def test_old_session_files_are_deleted(self):
        now = time.time()
        self.turn(1, "old", now)
        (old,) = (self.home / "sessions").iterdir()
        self.turn(1, "recent", now)
        os.utime(old, (now - 2 * 86400,) * 2)
        self.turn(1, "new", now)
        self.assertFalse(old.exists())
        self.assertEqual(len(list((self.home / "sessions").iterdir())), 2)

    def test_silence_is_explained_in_the_log(self):
        def reason():
            path = self.home / "companion.log"
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            path.unlink(missing_ok=True)
            return text
        self.turn(5)
        self.assertIn("Stop: silent, the turn was shorter than min_turn_seconds", reason())
        self.say({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"})
        self.say({"hook_event_name": "Notification", "notification_type": "permission_prompt"}, 1005.0)
        self.assertIn("Notification: silent, it belongs to a question", reason())
        self.settings["announce"]["error"] = False
        self.say({"hook_event_name": "StopFailure"})
        self.assertIn('StopFailure: silent, "error" is switched off', reason())
        self.settings["enabled"] = False
        self.say({"hook_event_name": "Notification", "notification_type": "elicitation_dialog"})
        self.assertIn("Notification: silent, all announcements are switched off", reason())
        self.say({"hook_event_name": "UserPromptSubmit"})
        self.say(tool("npm test", "ok"))
        self.assertEqual(reason(), "")  # Nothing to say, so nothing to explain.

    def test_errors(self):
        self.assertEqual(self.say({"hook_event_name": "StopFailure", "error": "server_error"}),
                         "Sam, Claude stopped with an error in My App.")
        self.assertEqual(self.say({"hook_event_name": "StopFailure", "error": "rate_limit"}),
                         "Sam, Claude hit a rate limit in My App.")

    def test_completed_pushes(self):
        for output, ref in ((UPDATED, "main"), (NEW, "feat/x"), (FORCED, "feat/x")):
            payload = tool("git add . && git -C sub push -u origin x 2>&1 | tail -n 3", output)
            self.assertEqual(self.say(payload), "Sam, code pushed from r.")  # Not the session's project.
            self.assertEqual(events.push(payload, 1000.0)["ref"], ref)

    def test_push_from_powershell_and_text_response(self):
        payload = tool("git push", name="PowerShell")
        payload["tool_response"] = UPDATED.replace("\n", "\r\n")
        self.assertEqual(events.push(payload, 1000.0)["ref"], "main")

    def test_things_that_are_not_pushes(self):
        fetched = "From github.com:o/r\n   1a2b3c4..5d6e7f8  main -> origin/main\nEverything up-to-date\n"
        for payload in (
            tool('echo "git push"', "git push"),
            tool("git push --dry-run", UPDATED),
            tool("git push -n origin main", UPDATED),
            tool("git push", "Everything up-to-date\n"),
            tool("git pull && git push", fetched),
            tool("git push origin --delete x", "To r\n - [deleted]         x\n"),
            tool("cat log.txt", UPDATED),
            tool("git push", UPDATED, name="Read"),
        ):
            self.assertIsNone(self.say(payload), payload)
            self.assertIsNone(events.push(payload, 1000.0), payload)

    def test_failed_pushes(self):
        failed = "Sam, git push failed in r."
        self.assertEqual(self.say(tool("git push", REJECTED, "PostToolUseFailure")), failed)
        self.assertEqual(self.say(tool("git push 2>&1 | tail -5", REJECTED)), failed)
        hidden = "error: failed to push some refs\n"  # From a pre-push check, before any "To" line.
        self.assertEqual(self.say(tool("git push", hidden, "PostToolUseFailure")), "Sam, git push failed in My App.")
        self.assertIsNone(self.say(tool("npm test", "1 failed", "PostToolUseFailure")))

    def test_project_and_name(self):
        stop = {"hook_event_name": "StopFailure"}
        self.assertIn("in api.", self.say({**stop, "cwd": "/home/me/api/"}))
        self.assertIn("in your project.", self.say({**stop, "cwd": ""}))
        odd = self.say({**stop, "cwd": "/x/a\n\x07[[rate 900]]" + "b" * 90})
        self.assertNotIn("[[", odd)
        self.assertNotIn("\n", odd)
        self.assertLess(len(odd), 110)
        self.settings["name"] = ""
        self.assertEqual(self.say(stop), "Claude stopped with an error in My App.")

    def test_folder_inside_a_repository_is_called_by_the_repository(self):
        stop = {"hook_event_name": "StopFailure"}
        with tempfile.TemporaryDirectory() as folder:
            inside = Path(folder) / "my-app" / "src" / "components"
            inside.mkdir(parents=True)
            self.assertIn("in components.", self.say({**stop, "cwd": str(inside)}))
            (Path(folder) / "my-app" / ".git").mkdir()
            self.assertIn("in my-app.", self.say({**stop, "cwd": str(inside)}))
            self.assertIn("in my-app.", self.say({**stop, "cwd": str(inside.parent.parent)}))
            worktree = inside / "worktree"  # Has a file named .git instead of a folder.
            worktree.mkdir()
            (worktree / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
            self.assertIn("in worktree.", self.say({**stop, "cwd": str(worktree)}))

    def test_settings_repository_in_the_home_folder_is_not_the_project(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".git").mkdir()
            (Path(folder) / "notes").mkdir()
            with mock.patch.dict(os.environ, {"HOME": folder, "USERPROFILE": folder}):
                said = self.say({"hook_event_name": "StopFailure", "cwd": str(Path(folder) / "notes")})
        self.assertIn("in notes.", said)

    def test_each_switch_silences_its_announcement(self):
        payloads = {
            "permission": {"hook_event_name": "Notification", "notification_type": "permission_prompt"},
            "finished": {"hook_event_name": "Stop", "session_id": "new"},
            "error": {"hook_event_name": "StopFailure"},
            "push": tool("git push", UPDATED),
        }
        for key, payload in payloads.items():
            self.settings["announce"][key] = False
            self.assertIsNone(self.say(payload), key)
            self.settings["announce"][key] = True
        self.settings["enabled"] = False
        for payload in payloads.values():
            self.assertIsNone(self.say(payload))

    def test_odd_payloads_are_ignored(self):
        for payload in ({}, {"hook_event_name": "Other"},
                        {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": None}):
            self.assertIsNone(self.say(payload))


    def test_git_options_before_push(self):
        for options in ("", "-C ../x", '-C "my app"', '-c user.name="A B" -c x=y', "--no-pager", "--git-dir=x/.git"):
            self.assertIsNotNone(events.push(tool(f"git {options} push", UPDATED), 1000.0), options)
        for command in (r'& "C:\Program Files\Git\bin\git.exe" push', "git subtree push --prefix=dist origin gh-pages"):
            self.assertIsNotNone(events.push(tool(command, UPDATED), 1000.0), command)
        started = time.monotonic()
        for odd in ("git" + " -c" * 5000, "git" + " --a" * 5000, "git" + ' -c "a"' * 5000, "git " + "-" * 5000):
            self.assertIsNone(events.push(tool(odd, UPDATED), 1000.0))
        self.assertLess(time.monotonic() - started, 5)

    def test_translated_git_output(self):
        new = "To github.com:o/r.git\n * [neuer Branch]      feat/x -> feat/x\n"
        self.assertFalse(events.push(tool("git push", new), 1000.0)["failed"])
        refused = "To github.com:o/r.git\n ! [zur\u00fcckgewiesen]        main -> main (fetch first)\n"
        self.assertTrue(events.push(tool("git push", refused), 1000.0)["failed"])


class LocatedTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        (self.base / "main app").mkdir()
        (self.base / "other app" / "api").mkdir(parents=True)

    def folder(self, command, event="PostToolUse"):
        payload = tool(command, event=event, cwd=str(self.base / "main app"))
        return Path(events.located(payload)["cwd"]).resolve()

    def test_follows_a_leading_cd(self):
        other = self.base / "other app"
        self.assertEqual(self.folder('cd "../other app" && git push -q'), other)
        self.assertEqual(self.folder("cd '../other app'; git push"), other)
        self.assertEqual(self.folder("cd ../other\\ app/api && git push"), other / "api")
        self.assertEqual(self.folder(f'cd "{other.as_posix()}"\ngit push', "PostToolUseFailure"), other)

    def test_follows_git_bash_style_windows_paths(self):
        if self.base.drive:
            path = "/" + self.base.drive[0].lower() + self.base.as_posix()[2:] + "/other app"
            self.assertEqual(self.folder(f'cd "{path}" && git push'), self.base / "other app")

    def test_otherwise_keeps_the_session_folder(self):
        for command in ("git push", 'cd "$APP" && git push', "cd missing && git push", "cd && git push",
                        "cdx && git push"):
            self.assertEqual(self.folder(command), self.base / "main app", command)
        self.assertEqual(events.located({"cwd": "/x"}), {"cwd": "/x"})


class QuietPushTest(unittest.TestCase):
    """`git push -q` prints nothing, so git's own record of the push is the evidence."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name) / "My App"
        self.repo.mkdir()
        self.git("init", "-q", "--bare", "../remote.git")
        self.git("init", "-q", "-b", "feat/x")
        self.git("remote", "add", "origin", "../remote.git")
        self.git("commit", "-q", "--allow-empty", "-m", "one")

    def git(self, *arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
                       cwd=self.repo, check=True, capture_output=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": f"{PUSHED_AT} +0000"})

    def ref(self, command="git push -q origin feat/x 2>&1 | tail -1", output="", event="PostToolUse", later=0, **extra):
        payload = tool(command, output, event, cwd=str(self.repo), **extra)
        found = events.push(payload, PUSHED_AT + 1 + later)
        return found and not found["failed"] and found["ref"] or None

    def test_quiet_push_with_and_without_upstream(self):
        self.assertIsNone(self.ref())
        self.git("push", "-q", "origin", "feat/x")
        self.assertEqual(self.ref(), "feat/x")
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.git("push", "-q", "-u", "origin", "feat/x")
        self.assertEqual(self.ref(), "feat/x")

    def test_push_counts_when_a_later_part_of_the_command_failed(self):
        self.git("push", "-q", "origin", "feat/x")
        self.assertEqual(self.ref("git push -q && gh pr checks", "pending", "PostToolUseFailure"), "feat/x")

    def test_older_push_is_not_announced_again(self):
        self.git("push", "-q", "origin", "feat/x")
        self.assertIsNone(self.ref(later=30, duration_ms=2000))
        self.assertEqual(self.ref(later=30, duration_ms=40000), "feat/x")
        self.assertIsNone(self.ref(later=300))

    def test_not_a_completed_push(self):
        self.git("push", "-q", "origin", "feat/x")
        self.assertIsNone(self.ref("git push --dry-run -q"))
        self.assertIsNone(self.ref("git status"))
        self.assertIsNone(self.ref(output="Everything up-to-date"))
        self.assertIsNone(self.ref(output=REJECTED))

    def test_fetch_is_not_a_push(self):
        self.git("push", "-q", "origin", "feat/x")
        self.git("update-ref", "-d", "refs/remotes/origin/feat/x")
        self.git("fetch", "-q", "origin")
        self.assertIsNone(self.ref("git fetch -q; git push -q"))


if __name__ == "__main__":
    unittest.main()
