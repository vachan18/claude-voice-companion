import copy
import itertools
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT  # noqa: F401
import ci
import config
import speech


def run(conclusion=None):
    return {"status": "completed" if conclusion else "in_progress", "conclusion": conclusion or ""}


class ResultTest(unittest.TestCase):
    def check(self, expected, *checks):
        """Also proves that it stops: anything read after the last check is an error."""
        self.assertEqual(ci.result(iter(checks)), expected)

    def test_passes_after_two_complete_checks(self):
        done = [run("success"), run("skipped"), run("neutral")]
        self.check("passed", [], [run()], done, done)

    def test_fails_at_once_while_others_still_run(self):
        for conclusion in ("failure", "timed_out", "startup_failure", "action_required"):
            self.assertEqual(ci.result(iter([[run(), run(conclusion)]])), "failed")

    def test_second_workflow_that_appears_late(self):
        self.check("failed", [run("success")], [run("success"), run()], [run("success"), run("failure")])

    def test_cancelled(self):
        done = [run("success"), run("cancelled")]
        self.check("cancelled", done, done)

    def test_only_a_run_that_did_something_counts_as_passed(self):
        for conclusions, expected in (
            (["skipped"], None), (["skipped", "skipped"], None), (["neutral"], "passed"),
            (["stale"], "unknown"), (["success", "stale"], "unknown"), (["stale", "cancelled"], "cancelled"),
        ):
            done = [run(conclusion) for conclusion in conclusions]
            self.check(expected, done, done)

    def test_no_runs_is_silent(self):
        reads = itertools.count()
        self.assertIsNone(ci.result([] for _ in reads))
        self.assertLessEqual(next(reads) * ci.INTERVAL, 150)

    def test_five_minutes_of_errors_in_a_row(self):
        self.check("unknown", *[None] * 20)
        done = [run("success")]
        self.check("passed", *[None] * 19, [run()], *[None] * 19, done, done)

    def test_time_limit(self):
        reads = itertools.count()
        self.assertEqual(ci.result([run()] for _ in reads), "unknown")
        self.assertAlmostEqual(next(reads) * ci.INTERVAL, 3600, delta=60)


class WatchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.settings = copy.deepcopy(config.DEFAULTS)
        self.spoken = []
        for target, name, new in (
            (speech, "speak", lambda text, *rest: self.spoken.append(text) or True),
            (ci.time, "sleep", lambda seconds: None),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def watch(self):
        ci.watch("/x/My App", "abc", "main", "github.com/o/r", home=self.home)

    def test_sentences(self):
        for result, text in (
            ("passed", "CI passed in My App."), ("failed", "CI failed in My App."),
            ("cancelled", "CI was cancelled in My App."), ("unknown", "I could not get the CI result for My App."),
        ):
            with mock.patch.object(ci, "result", return_value=result):
                self.watch()
            self.assertEqual(self.spoken.pop(), text)
        with mock.patch.object(ci, "result", return_value=None):
            self.watch()
        self.assertEqual(self.spoken, [])

    def test_run_cancelled_by_a_newer_push_is_silent(self):
        def gh(newest):
            def answer(command, cwd):
                if "--commit=abc" in command:
                    return subprocess.CompletedProcess(command, 0, json.dumps([run("cancelled")]).encode(), b"")
                self.assertIn("--branch=main", command)
                return subprocess.CompletedProcess(command, 0 if newest is not None else 1, json.dumps(newest).encode(), b"")
            return mock.patch.object(ci, "_run", side_effect=answer)
        for newest, spoken in (
            ([{"headSha": "def"}], []),
            ([{"headSha": "abc"}], ["CI was cancelled in My App."]),  # Cancelled by a person.
            ([], ["CI was cancelled in My App."]),
            (None, ["CI was cancelled in My App."]),  # GitHub could not be asked.
        ):
            self.spoken.clear()
            with gh(newest):
                self.watch()
            self.assertEqual(self.spoken, spoken, newest)

    def test_reads_gh_output_and_treats_failures_as_errors(self):
        def answer(code, out):
            return mock.patch.object(ci, "_run", return_value=subprocess.CompletedProcess([], code, out, b""))
        with answer(0, b'[{"status": "completed", "conclusion": "success"}]'):
            self.assertEqual(ci.runs("gh", "abc", "main", "github.com/o/r"), [run("success")])
        with answer(1, b""):
            self.assertIsNone(ci.runs("gh", "abc", "main", "github.com/o/r"))
        with answer(0, b"oops"):
            self.assertIsNone(ci.runs("gh", "abc", "main", "github.com/o/r"))
        with mock.patch.object(ci, "_run", side_effect=subprocess.TimeoutExpired("gh", 20)):
            self.assertIsNone(ci.runs("gh", "abc", "main", "github.com/o/r"))

    def test_one_watcher_for_each_push(self):
        with mock.patch.object(ci, "result", side_effect=lambda checks: self.watch() or "passed") as result:
            self.watch()
        self.assertEqual(result.call_count, 1)

    def test_lock_file_is_removed(self):
        with mock.patch.object(ci, "result", return_value="passed"):
            self.watch()
        self.assertEqual(list(self.home.glob("ci-*")), [])

    def test_old_lock_files_of_stopped_watchers_are_removed(self):
        self.home.mkdir()
        for name, age in (("ci-old.lock", 2 * 86400), ("ci-new.lock", 60), ("speech.lock", 2 * 86400)):
            (self.home / name).touch()
            os.utime(self.home / name, (time.time() - age,) * 2)
        with mock.patch.object(ci, "result", return_value="passed"):
            self.watch()
        self.assertEqual({path.name for path in self.home.glob("*.lock")}, {"ci-new.lock", "speech.lock", "log.lock"})

    def test_start(self):
        pushed = {"failed": False, "cwd": "/x/My App", "commit": "abc", "ref": "main", "url": "git@github.com:o/r.git"}
        with mock.patch.object(ci.shutil, "which", return_value="gh") as which, \
                mock.patch.object(ci, "signed_in", return_value=True) as signed_in, \
                mock.patch.object(config, "background") as background:
            ci.start(pushed, self.home)
            background.assert_called_once_with(["watch", "/x/My App", "abc", "main", "github.com/o/r"], self.home)
            background.reset_mock()
            ci.start({**pushed, "url": "https://gitlab.com/o/r.git"}, self.home)
            ci.start({**pushed, "commit": ""}, self.home)
            self.assertNotIn("signed out", (self.home / "companion.log").read_text(encoding="utf-8"))
            signed_in.return_value = False
            ci.start(pushed, self.home)
            self.assertIn("signed out", (self.home / "companion.log").read_text(encoding="utf-8"))
            signed_in.return_value, which.return_value = True, None
            ci.start(pushed, self.home)
            background.assert_not_called()

    def test_start_names_the_repository_and_not_the_folder_inside_it(self):
        inside = self.home / "my-app" / "src"
        inside.mkdir(parents=True)
        (self.home / "my-app" / ".git").mkdir()
        pushed = {"failed": False, "cwd": str(inside), "commit": "abc", "ref": "main", "url": "git@github.com:o/r.git"}
        with mock.patch.object(ci.shutil, "which", return_value="gh"), \
                mock.patch.object(ci, "signed_in", return_value=True), \
                mock.patch.object(ci.events, "remotes_of", return_value={}), \
                mock.patch.object(config, "background") as background:
            ci.start(pushed, self.home)
        self.assertEqual(background.call_args[0][0][1], str(self.home / "my-app"))

    def test_github_addresses(self):
        for url, expected in (
            ("https://github.com/o/r.git", "github.com/o/r"), ("https://github.com/o/r", "github.com/o/r"),
            ("https://user@github.com/o/my.app.git", "github.com/o/my.app"), ("git@github.com:o/r.git", "github.com/o/r"),
            ("github.com:123/r.git", "github.com/123/r"), ("ssh://git@github.com/o/r.git", "github.com/o/r"),
            ("ssh://git@ssh.github.com:443/o/r.git", "github.com/o/r"), ("git@github-work:o/r.git", "github.com/o/r"),
            ("git@github.com-work:o/r.git", "github.com/o/r"), ("git@work.github.com:o/r.git", "github.com/o/r"),
            ("https://github.company.com/o/r.git", "github.company.com/o/r"),
            ("https://github.example.com/o/r.git", "github.example.com/o/r"),
            ("https://gitlab.com/github/r.git", None), ("C:/github/o/r.git", None), ("../remote.git", None), ("", None),
        ):
            self.assertEqual(ci.repository(url), expected, url)

    def test_watch_asks_every_15_seconds_and_works_without_the_project_folder(self):
        waits, commands = [], []
        answers = iter([b"[]", b'[{"status": "in_progress", "conclusion": ""}]'] +
                       [b'[{"status": "completed", "conclusion": "success"}]'] * 2)

        def answer(command, cwd):
            self.assertTrue(Path(cwd).is_dir())
            commands.append(command)
            return subprocess.CompletedProcess(command, 0, next(answers), b"")
        with mock.patch.object(ci, "_run", answer), mock.patch.object(ci.time, "sleep", waits.append):
            ci.watch("/deleted/My App", "abc", "main", "github.com/o/r", home=self.home)
        self.assertEqual(self.spoken, ["CI passed in My App."])
        self.assertEqual(waits, [15, 15, 15])
        for part in ("--commit=abc", "--branch=main", "--repo=github.com/o/r"):
            self.assertIn(part, commands[0])

    def test_pull_request_runs_of_the_original_repository_count(self):
        def answer(command, cwd):
            if "--repo=github.com/o/gone" in command:
                return subprocess.CompletedProcess(command, 1, b"", b"")
            mine = "--repo=github.com/me/r" in command
            self.assertEqual("--event=pull_request" in command, not mine)
            out = b"[]" if mine else b'[{"status": "completed", "conclusion": "failure"}]'
            return subprocess.CompletedProcess(command, 0, out, b"")
        with mock.patch.object(ci, "_run", answer):
            ci.watch("/x/My App", "abc", "main", "github.com/me/r", "github.com/o/gone", "github.com/o/r", home=self.home)
        self.assertEqual(self.spoken, ["CI failed in My App."])

    def test_switched_off_while_ci_runs(self):
        self.home.mkdir()
        for settings in ('{"enabled": false}', '{"announce": {"ci": false}}'):
            (self.home / "config.json").write_text(settings, encoding="utf-8")
            with mock.patch.object(ci, "result", return_value="passed"):
                self.watch()
        self.assertEqual(self.spoken, [])


if __name__ == "__main__":
    unittest.main()
