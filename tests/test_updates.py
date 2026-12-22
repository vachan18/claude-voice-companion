import copy
import json
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT  # noqa: F401
import config
import updates

DAY = 86400


class UpdatesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.settings = copy.deepcopy(config.DEFAULTS)
        self.latest = "0.3.0"
        self.requests = 0
        self.spoken = []
        for target, name, new in (
            (updates, "installed", lambda: "0.2.0"),
            (updates, "_fetch", self.fetch),
            (config, "background", lambda arguments, home: self.spoken.append(arguments)),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def fetch(self):
        self.requests += 1
        return self.latest

    def notice(self, now=1000000.0):
        return updates.notice(self.settings, self.home, now)

    def test_new_version_is_shown_with_the_command(self):
        text = self.notice()
        for part in ("0.3.0", "0.2.0", "claude plugin update voice-companion@voice-companion"):
            self.assertIn(part, text)

    def test_shown_every_session_but_spoken_once_per_version(self):
        self.assertTrue(self.notice())
        self.assertTrue(self.notice(1000100.0))
        self.assertEqual(self.spoken, [["say-update", "0.3.0"]])
        self.latest = "0.4.0"
        self.assertIn("0.4.0", self.notice(1000000.0 + DAY + 1))
        self.assertEqual(len(self.spoken), 2)

    def test_asks_github_at_most_once_a_day_even_when_it_fails(self):
        self.latest = None
        self.assertIsNone(self.notice())
        self.assertIsNone(self.notice(1000100.0))
        self.assertEqual(self.requests, 1)
        self.latest = "0.3.0"
        self.assertTrue(self.notice(1000000.0 + DAY + 1))
        self.assertEqual(self.requests, 2)

    def test_failed_check_keeps_the_last_known_version(self):
        self.notice()
        self.latest = None
        self.assertIn("0.3.0", self.notice(1000000.0 + DAY + 1))

    def test_same_or_older_version_is_silent(self):
        for version in ("0.2.0", "0.1.9", "0.0.10"):
            self.latest = version
            (self.home / "update.json").unlink(missing_ok=True)
            self.assertIsNone(self.notice(), version)
        self.assertEqual(self.spoken, [])

    def test_versions_are_compared_as_numbers(self):
        self.latest = "0.10.0"
        self.assertIn("0.10.0", self.notice())

    def test_switched_off_never_contacts_github(self):
        self.settings["announce"]["update"] = False
        self.assertIsNone(self.notice())
        self.settings["announce"]["update"] = True
        self.settings["enabled"] = False
        self.assertIsNone(self.notice())
        self.assertEqual(self.requests, 0)

    def test_sessions_that_start_together_say_it_once(self):
        together = threading.Barrier(2)

        def fetch():
            time.sleep(0.2)  # Long enough for the other session to arrive.
            return self.latest

        def session():
            together.wait()
            shown.append(self.notice())
        shown = []
        with mock.patch.object(updates, "_fetch", fetch):
            sessions = [threading.Thread(target=session) for _ in range(2)]
            for one in sessions:
                one.start()
            for one in sessions:
                one.join()
        self.assertEqual([bool(text) for text in shown], [True, True])
        self.assertEqual(self.spoken, [["say-update", "0.3.0"]])

    def test_damaged_saved_state_is_ignored(self):
        self.home.mkdir()
        for saved in ("{oops", "[]", '{"checked": "x", "latest": 5}', '{"checked": 9e99, "latest": null, "spoken": null}'):
            (self.home / "update.json").write_text(saved, encoding="utf-8")
            self.assertTrue(self.notice(), saved)


class FetchTest(unittest.TestCase):
    def fetch(self, code, out):
        done = subprocess.CompletedProcess([], code, out, b"")
        with mock.patch.object(config, "run", return_value=done) as run:
            result = updates._fetch()
        self.command = run.call_args[0][0]
        return result

    def test_reads_the_version(self):
        self.assertEqual(self.fetch(0, b'{"version": "1.2.3"}'), "1.2.3")
        self.assertIn("--max-time", self.command)

    def test_anything_but_a_plain_version_is_refused(self):
        for out in (b"", b"oops", b"[]", b"{}", b'{"version": 3}', b'{"version": "1.2"}',
                    b'{"version": "1.2.3; rm -rf /"}', b'{"version": "1.2.3\\n"}', b"\xff"):
            self.assertIsNone(self.fetch(0, out), out)
        self.assertIsNone(self.fetch(22, b'{"version": "1.2.3"}'))

    def test_installed_version_is_the_plugin_version(self):
        plugin = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(updates.installed(), plugin["version"])


if __name__ == "__main__":
    unittest.main()
