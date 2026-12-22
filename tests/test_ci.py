import copy
import itertools
import subprocess
import tempfile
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

    def test_no_runs_is_silent(self):
        reads = itertools.count()
        self.assertIsNone(ci.result([] for _ in reads))
        self.assertLessEqual(next(reads) * ci.INTERVAL, 150)

    def test_five_errors_in_a_row(self):
        self.check("unknown", *[None] * 5)
        done = [run("success")]
        self.check("passed", *[None] * 4, [run()], *[None] * 4, done, done)

    def test_time_limit(self):
        reads = itertools.count()
        self.assertEqual(ci.result([run()] for _ in reads), "unknown")
        self.assertAlmostEqual(next(reads) * ci.INTERVAL, 3600, delta=60)


class WatchTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.repo = Path(folder.name) / "My App"
        self.repo.mkdir()
        self.settings = copy.deepcopy(config.DEFAULTS)
        self.spoken = []
        for target, name, new in (
            (speech, "speak", lambda text, *rest: self.spoken.append(text) or True),
            (ci.time, "sleep", lambda seconds: None),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *arguments):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
                              cwd=self.repo, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def test_sentences(self):
        for result, text in (
            ("passed", "CI passed in My App."), ("failed", "CI failed in My App."),
            ("cancelled", "CI was cancelled in My App."), ("unknown", "I could not get the CI result for My App."),
        ):
            with mock.patch.object(ci, "result", return_value=result):
                ci.watch(str(self.repo), "abc", self.home)
            self.assertEqual(self.spoken.pop(), text)
        with mock.patch.object(ci, "result", return_value=None):
            ci.watch(str(self.repo), "abc", self.home)
        self.assertEqual(self.spoken, [])

    def test_reads_gh_output_and_treats_failures_as_errors(self):
        def answer(code, out):
            return mock.patch.object(ci, "_run", return_value=subprocess.CompletedProcess([], code, out, b""))
        with answer(0, b'[{"status": "completed", "conclusion": "success"}]'):
            self.assertEqual(ci.runs("gh", str(self.repo), "abc"), [run("success")])
        with answer(1, b""):
            self.assertIsNone(ci.runs("gh", str(self.repo), "abc"))
        with answer(0, b"oops"):
            self.assertIsNone(ci.runs("gh", str(self.repo), "abc"))
        with mock.patch.object(ci, "_run", side_effect=subprocess.TimeoutExpired("gh", 20)):
            self.assertIsNone(ci.runs("gh", str(self.repo), "abc"))

    def test_one_watcher_for_each_commit(self):
        with speech.turn(self.home, 0, "ci-abc.lock"), mock.patch.object(ci, "result") as result:
            ci.watch(str(self.repo), "abc", self.home)
        result.assert_not_called()

    def test_lock_file_is_removed(self):
        with mock.patch.object(ci, "result", return_value="passed"):
            ci.watch(str(self.repo), "abc", self.home)
        self.assertEqual(list(self.home.glob("ci-*")), [])

    def test_start_resolves_the_pushed_branch(self):
        self.git("init", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/o/r.git")
        self.git("commit", "--allow-empty", "-m", "one")
        first = self.git("rev-parse", "HEAD")
        self.git("switch", "-c", "other")
        self.git("commit", "--allow-empty", "-m", "two")
        with mock.patch.object(ci, "_signed_in", return_value=True), mock.patch.object(config, "background") as background:
            ci.start(str(self.repo), "main", self.home)
            background.assert_called_once_with(["watch", str(self.repo), first], self.home)
            background.reset_mock()
            ci.start(str(self.repo), "missing", self.home)
            ci.start(str(self.repo), "--all", self.home)
            background.assert_not_called()

    def test_project_that_is_not_on_github_is_skipped(self):
        self.git("init", "-b", "main")
        self.git("remote", "add", "origin", "https://gitlab.com/o/r.git")
        self.git("commit", "--allow-empty", "-m", "one")
        with mock.patch.object(ci, "_signed_in", return_value=True), mock.patch.object(config, "background") as background:
            ci.start(str(self.repo), "main", self.home)
        background.assert_not_called()

    def test_without_gh_nothing_starts_and_it_is_logged(self):
        with mock.patch.object(ci.shutil, "which", return_value=None), mock.patch.object(config, "background") as background:
            ci.start(str(self.repo), "main", self.home)
        background.assert_not_called()
        self.assertIn("GitHub CLI", (self.home / "companion.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
