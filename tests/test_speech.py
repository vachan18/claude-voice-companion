import copy
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT
import config
import speech

SUFFIX = ".aiff" if sys.platform == "darwin" else ".wav"
HOLD = """
import sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import config
home = Path(sys.argv[2])
with config.turn(home, 30) as mine:
    start = time.time()
    time.sleep(0.3)
    (home / ("held-" + sys.argv[3])).write_text(f"{mine} {start} {time.time()}")
"""


class SpeechTest(unittest.TestCase):
    """These use the real voice of the system they run on, writing to a file."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "voice companion"
        self.home.mkdir()
        self.settings = copy.deepcopy(config.DEFAULTS)
        self.output = self.home / ("speech" + SUFFIX)

    def log(self):
        path = self.home / "companion.log"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_creates_audio(self):
        self.assertTrue(speech.speak("Sam, CI passed in My App.", self.settings, self.home, self.output), self.log())
        self.assertGreater(self.output.stat().st_size, 1024)

    def test_installed_voice_and_each_speed(self):
        voices = speech.voices()
        self.assertTrue(voices)
        self.settings["voice"] = voices[0]
        sizes = {}
        for speed in config.SPEEDS:
            self.settings["speed"] = speed
            self.assertTrue(speech.speak("Permission needed in My App.", self.settings, self.home, self.output), self.log())
            sizes[speed] = self.output.stat().st_size
        self.assertGreater(sizes["slow"], sizes["fast"])
        self.assertEqual(self.log(), "")

    def test_every_listed_voice_can_speak(self):
        # macOS has dozens of voices, so a few are enough there.
        for voice in speech.voices()[:8]:
            self.settings["voice"] = voice
            self.output.unlink(missing_ok=True)
            self.assertTrue(speech.speak("Hello.", self.settings, self.home, self.output), voice)
            self.assertGreater(self.output.stat().st_size, 1024, voice)
        self.assertEqual(self.log(), "")

    @unittest.skipUnless(sys.platform == "win32", "Windows voices")
    def test_windows_voice_names_can_be_short_or_old(self):
        listed = speech.voices()
        self.assertEqual(len(listed), len(set(listed)))
        self.assertIn("Microsoft Zira", listed)
        audio = {}
        for name in ("Zira", "zira", "Microsoft Zira", "Microsoft Zira Desktop", "David"):
            self.settings["voice"] = name
            self.assertTrue(speech.speak("Hello.", self.settings, self.home, self.output))
            audio[name] = self.output.read_bytes()
        david = audio.pop("David")
        self.assertEqual(len(set(audio.values())), 1)
        self.assertNotIn(david, audio.values())
        self.assertEqual(self.log(), "")

    @unittest.skipUnless(sys.platform == "win32", "Windows voices")
    def test_older_windows_speech_is_used_if_the_newer_one_fails(self):
        broken = speech.WINDOWS_SPEAK.replace("Windows.Media.SpeechSynthesis", "Windows.Media.Missing")
        self.assertNotEqual(broken, speech.WINDOWS_SPEAK)
        self.settings["voice"] = "Microsoft Zira"
        with mock.patch.object(speech, "WINDOWS_SPEAK", broken):
            self.assertTrue(speech.speak("Hello.", self.settings, self.home, self.output))
        self.assertGreater(self.output.stat().st_size, 1024)
        self.assertEqual(self.log(), "")

    def test_unknown_voice_falls_back_and_is_logged(self):
        self.settings["voice"] = "No Such Voice"
        self.assertTrue(speech.speak("Hello.", self.settings, self.home, self.output))
        self.assertGreater(self.output.stat().st_size, 1024)
        self.assertIn("voice", self.log())

    def test_special_characters_are_only_text(self):
        marker = self.home / "marker"
        text = f"a\"; $(New-Item '{marker}') `touch '{marker}'` $(touch '{marker}') ' caf\u00e9 \u0928"
        self.assertTrue(speech.speak(text, self.settings, self.home, self.output), self.log())
        self.assertFalse(marker.exists())

    def test_one_at_a_time_across_processes(self):
        running = [
            subprocess.Popen([sys.executable, "-c", HOLD, str(ROOT / "companion"), str(self.home), str(number)])
            for number in range(4)
        ]
        for process in running:
            self.assertEqual(process.wait(30), 0)
        held = sorted(path.read_text().split() for path in self.home.glob("held-*"))
        self.assertEqual([row[0] for row in held], ["True"] * 4)
        times = sorted((float(row[1]), float(row[2])) for row in held)
        for earlier, later in zip(times, times[1:]):
            self.assertGreaterEqual(later[0], earlier[1])

    def test_voice_program_that_hangs_or_is_missing(self):
        for error in (subprocess.TimeoutExpired("voice", 30), FileNotFoundError()):
            with mock.patch.object(speech.subprocess, "run", side_effect=error):
                self.assertFalse(speech.speak("Hello.", self.settings, self.home, self.output))
            self.assertIn(type(error).__name__, self.log())

    def test_muted_messages_are_dropped_except_the_test_message(self):
        config.mute(self.home, time.time() + 600)
        with mock.patch.object(speech.subprocess, "run", side_effect=AssertionError("spoke while muted")):
            self.assertFalse(speech.speak("Hello.", self.settings, self.home))
        self.assertIn("muted", self.log())
        self.assertTrue(speech.speak("Hello.", self.settings, self.home, self.output, even_if_muted=True))
        self.assertTrue(self.output.exists())

    def test_mute_also_silences_a_message_that_is_already_waiting(self):
        waiting = []
        with config.turn(self.home, 1):
            thread = threading.Thread(
                target=lambda: waiting.append(speech.speak("Late.", self.settings, self.home, self.output)))
            thread.start()
            time.sleep(0.3)
            config.mute(self.home, time.time() + 600)
        thread.join(30)
        self.assertEqual(waiting, [False])
        self.assertFalse(self.output.exists())

    def test_message_that_waits_too_long_is_dropped(self):
        with config.turn(self.home, 1) as mine:
            self.assertTrue(mine)
            with mock.patch.object(speech, "MAX_WAIT", 0.3):
                started = time.time()
                self.assertFalse(speech.speak("Late.", self.settings, self.home, self.output))
                self.assertLess(time.time() - started, 5)
        self.assertFalse(self.output.exists())
        self.assertIn("dropped", self.log())


if __name__ == "__main__":
    unittest.main()
