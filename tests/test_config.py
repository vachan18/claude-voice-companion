import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT  # noqa: F401
import config


class ConfigTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "voice companion"

    def write(self, text, encoding="utf-8"):
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "config.json").write_text(text, encoding=encoding)

    def test_missing_file_gives_defaults(self):
        settings = config.load(self.home)
        self.assertEqual(settings["min_turn_seconds"], 30)
        self.assertTrue(all(settings["announce"].values()))

    def test_partial_file_keeps_other_defaults(self):
        self.write('{"name": "Sam", "announce": {"push": false}}')
        settings = config.load(self.home)
        self.assertEqual(settings["name"], "Sam")
        self.assertFalse(settings["announce"]["push"])
        self.assertTrue(settings["announce"]["ci"])
        self.assertTrue(config.DEFAULTS["announce"]["push"])

    def test_file_saved_by_windows_powershell_with_a_bom(self):
        self.write('{"name": "Sam"}', encoding="utf-8-sig")
        self.assertEqual(config.load(self.home)["name"], "Sam")

    def test_invalid_json_gives_defaults_and_is_logged(self):
        self.write("{not json")
        self.assertEqual(config.load(self.home), config.DEFAULTS)
        self.assertIn("config.json", (self.home / "companion.log").read_text(encoding="utf-8"))

    def test_typing_mistake_does_not_turn_speech_back_on(self):
        self.write('{"enabled" : false, "name": "Sam",}')
        self.assertFalse(config.load(self.home)["enabled"])

    def test_wrong_types_use_the_default_and_are_reported(self):
        self.write('{"enabled": "no", "speed": "warp", "min_turn_seconds": true, "announce": {"ci": 1}}')
        settings, problem = config.read(self.home)
        self.assertEqual(settings, config.DEFAULTS)
        for key in ("enabled", "speed", "min_turn_seconds", "ci"):
            self.assertIn(key, problem)

    def test_impossible_turn_length_is_reported(self):
        for value in ("NaN", "Infinity", "-Infinity", "-5"):
            self.write(f'{{"min_turn_seconds": {value}}}')
            settings, problem = config.read(self.home)
            self.assertEqual(settings["min_turn_seconds"], 30, value)
            self.assertIn("min_turn_seconds", problem)
        for value in (0, 0.5, 90):
            self.write(json.dumps({"min_turn_seconds": value}))
            self.assertEqual(config.read(self.home), ({**config.DEFAULTS, "min_turn_seconds": value}, None))

    def test_mute_ends_by_itself_or_early(self):
        self.assertIsNone(config.muted_until(self.home, 1000.0))
        config.mute(self.home, 1600.0)
        self.assertEqual(config.muted_until(self.home, 1000.0), 1600.0)
        self.assertIsNone(config.muted_until(self.home, 1600.0))
        config.mute(self.home, None)
        self.assertIsNone(config.muted_until(self.home, 1000.0))
        config.mute(self.home, None)  # Already on.

    def test_damaged_mute_does_not_silence_forever(self):
        self.home.mkdir(parents=True, exist_ok=True)
        for text in ("", "soon", "nan", "inf", str(1000.0 + 2 * 86400)):  # The last: a clock moved back.
            (self.home / "muted-until").write_text(text, encoding="utf-8")
            self.assertIsNone(config.muted_until(self.home, 1000.0), text)

    def test_log_is_trimmed(self):
        for number in range(205):
            config.log(self.home, f"line {number}")
        lines = (self.home / "companion.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 200)
        self.assertTrue(lines[-1].endswith("line 204"))

    def test_log_keeps_every_line_from_several_processes(self):
        code = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import config\n"
                "for number in range(20): config.log(Path(sys.argv[2]), 'x')")
        running = [subprocess.Popen([sys.executable, "-c", code, str(ROOT / "companion"), str(self.home)]) for _ in range(4)]
        for process in running:
            self.assertEqual(process.wait(60), 0)
        self.assertEqual(len((self.home / "companion.log").read_text(encoding="utf-8").splitlines()), 80)

    def test_log_survives_damage(self):
        self.home.mkdir()
        (self.home / "companion.log").write_bytes(b"old \xff\n")
        config.log(self.home, "new")
        self.assertIn("new", (self.home / "companion.log").read_text(encoding="utf-8"))


class BackgroundTest(unittest.TestCase):
    def test_starts_this_program_in_the_settings_folder(self):
        with mock.patch.object(config.subprocess, "Popen") as start:
            config.background(["watch", "x"], ROOT)
        self.assertEqual(start.call_args[0][0], [sys.executable, str(ROOT / "companion"), "watch", "x"])
        self.assertEqual(start.call_args[1]["cwd"], str(ROOT))

    @unittest.skipUnless(sys.platform == "win32", "Windows process groups")
    def test_starts_even_if_leaving_the_process_group_is_refused(self):
        with mock.patch.object(config.subprocess, "Popen", side_effect=[OSError, None]) as start:
            config.background(["watch"], ROOT)
        first, second = (call[1]["creationflags"] for call in start.call_args_list)
        self.assertEqual(first ^ second, subprocess.CREATE_BREAKAWAY_FROM_JOB)


if __name__ == "__main__":
    unittest.main()
