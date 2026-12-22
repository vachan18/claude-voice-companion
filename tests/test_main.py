import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import ROOT
import config

spec = importlib.util.spec_from_file_location("companion_main", ROOT / "companion" / "__main__.py")
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)

SECRET = "hunter2marker"


class MainTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.spoken = []
        patch = mock.patch.object(main.speech, "speak", lambda text, *rest, **options: self.spoken.append(text) or True)
        patch.start()
        self.addCleanup(patch.stop)

    def hook(self, payload):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            main.hook(raw, self.home)
        self.assertEqual(out.getvalue(), "")

    def test_speaks_the_sentence(self):
        self.hook({"hook_event_name": "StopFailure", "cwd": "/x/api"})
        self.assertEqual(self.spoken, ["Claude stopped with an error in api."])

    def test_push_starts_the_ci_watcher_unless_switched_off(self):
        push = {"hook_event_name": "PostToolUse", "cwd": "/x/api", "tool_name": "Bash",
                "tool_input": {"command": "git push"}, "tool_response": "   1a2b3c4..5d6e7f8  main -> main"}
        with mock.patch.object(main.ci, "start") as start:
            self.hook(push)
            self.assertEqual(start.call_args[0][0]["ref"], "main")
            self.assertEqual(start.call_count, 1)
            for settings in ({"announce": {"ci": False}}, {"enabled": False}):
                start.reset_mock()
                (self.home / "config.json").write_text(json.dumps(settings), encoding="utf-8")
                self.hook(push)
                start.assert_not_called()

    def test_push_from_another_folder_names_that_folder(self):
        other = self.home / "other app"
        other.mkdir()
        with mock.patch.object(main.ci, "start"):
            self.hook({"hook_event_name": "PostToolUse", "cwd": str(self.home), "tool_name": "Bash",
                       "tool_input": {"command": 'cd "other app" && git push'},
                       "tool_response": "error: failed to push some refs"})
        self.assertEqual(self.spoken, ["Git push failed in other app."])

    def test_bad_input_is_silent(self):
        for raw in (b"", b"{oops", b"[]", b"null", b"\xff\xfe", b'{"hook_event_name": ["x"]}'):
            self.hook(raw)
        self.assertEqual(self.spoken, [])

    def test_real_process_exits_zero_and_prints_nothing_on_bad_input(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "companion"), "hook"], input=b"{oops", capture_output=True,
            env={**os.environ, "VOICE_COMPANION_HOME": str(self.home)},
        )
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))

    def test_internal_error_is_logged_by_type_only(self):
        with mock.patch.object(main.events, "sentence", side_effect=RuntimeError(SECRET)):
            self.hook({"hook_event_name": "Stop"})
        log = (self.home / "companion.log").read_text(encoding="utf-8")
        self.assertIn("RuntimeError", log)
        self.assertNotIn(SECRET, log)

    def test_private_text_is_never_spoken_or_saved(self):
        push = f"To r\n   1a2b3c4..5d6e7f8  main -> main\n{SECRET}"
        for payload in (
            {"hook_event_name": "UserPromptSubmit", "prompt": SECRET},
            {"hook_event_name": "Stop", "last_assistant_message": SECRET},
            {"hook_event_name": "StopFailure", "error": SECRET, "error_details": SECRET},
            {"hook_event_name": "Notification", "notification_type": "permission_prompt", "message": SECRET},
            {"hook_event_name": "PostToolUse", "tool_name": "Bash",
             "tool_input": {"command": f"git push # {SECRET}"}, "tool_response": {"stdout": "", "stderr": push}},
        ):
            self.hook({"cwd": "/x/api", "session_id": SECRET, **payload})
        self.assertGreaterEqual(len(self.spoken), 3)
        self.assertNotIn(SECRET, " ".join(self.spoken))
        for path in self.home.rglob("*"):
            self.assertNotIn(SECRET, path.name)
            if path.is_file():
                self.assertNotIn(SECRET, path.read_text(encoding="utf-8"))

    def test_update_prints_one_json_message_or_nothing(self):
        for text, expected in (("New version", {"systemMessage": "New version"}), (None, None)):
            out = io.StringIO()
            with mock.patch.object(main.updates, "notice", return_value=text), contextlib.redirect_stdout(out):
                main.update(self.home)
            self.assertEqual(json.loads(out.getvalue()) if out.getvalue() else None, expected)
        out = io.StringIO()
        with mock.patch.object(main.updates, "notice", side_effect=RuntimeError(SECRET)), contextlib.redirect_stdout(out):
            main.update(self.home)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn(SECRET, (self.home / "companion.log").read_text(encoding="utf-8"))

    def test_update_is_spoken(self):
        main.say_update("0.3.0", self.home)
        # On macOS, [[...]] in a name would be a command to the voice.
        (self.home / "config.json").write_text('{"name": "[[slnc 9]] Sam"}', encoding="utf-8")
        main.say_update("0.3.0", self.home)
        self.assertEqual(self.spoken, ["Voice Companion version 0.3.0 is available.",
                                       "slnc 9 Sam, Voice Companion version 0.3.0 is available."])

    def test_test_command_reports_the_setup(self):
        (self.home / "config.json").write_text("{oops", encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main.check(self.home)
        self.assertEqual(code, 0)
        self.assertEqual(len(self.spoken), 1)
        for word in ("Python", "Settings", "could not be read", "Voice", "GitHub CLI", "Speech"):
            self.assertIn(word, out.getvalue())

    def test_test_command_reports_a_signed_out_github_cli(self):
        for signed_in, expected in ((True, "GitHub CLI: OK"), (False, "signed out")):
            with mock.patch.object(main.shutil, "which", return_value="gh"), \
                    mock.patch.object(main.ci, "signed_in", return_value=signed_in), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                main.check(self.home)
            self.assertIn(expected, out.getvalue())

    def test_test_command_survives_a_github_cli_that_hangs_or_cannot_start(self):
        for error in (subprocess.TimeoutExpired("gh", 20), OSError()):
            self.spoken.clear()
            with mock.patch.object(main.shutil, "which", return_value="gh"), \
                    mock.patch.object(main.ci, "signed_in", side_effect=error), \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main.check(self.home), 0)
            self.assertIn("did not answer", out.getvalue())
            self.assertEqual(len(self.spoken), 1)

    def test_commands_reach_their_functions_outside_the_project_folder(self):
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        seen = []
        with mock.patch.dict(os.environ, {"VOICE_COMPANION_HOME": str(self.home)}), \
                mock.patch.object(main.ci, "watch", lambda *rest, home: seen.append((os.getcwd(), (*rest, home)))), \
                mock.patch.object(main, "update", lambda *rest: seen.append((os.getcwd(), rest))):
            for arguments in (["watch", "/x", "abc", "main", "github.com/o/r"], ["update"]):
                os.chdir(before)
                self.assertEqual(main.main(arguments), 0)
        folder = str(ROOT / "companion")
        self.assertEqual(seen, [(folder, ("/x", "abc", "main", "github.com/o/r", self.home)), (folder, (self.home,))])

    def mute(self, *arguments):
        before = os.getcwd()
        self.addCleanup(os.chdir, before)
        with mock.patch.dict(os.environ, {"VOICE_COMPANION_HOME": str(self.home)}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            code = main.main(["mute", *arguments])
        left = config.muted_until(self.home, time.time())
        return code, left and round((left - time.time()) / 60), out.getvalue()

    def test_mute_command(self):
        for arguments, minutes in (((), 60), (("15",), 15), (("1440",), 1440)):
            code, left, text = self.mute(*arguments)
            self.assertEqual((code, left), (0, minutes))
            self.assertIn("Muted until", text)
        for wrong in ("0", "-5", "1441", "soon", "1.5", "\u00b2"):
            self.assertEqual(self.mute(wrong)[:2], (2, 1440), wrong)  # Keeps what was set before.
        self.assertEqual(self.mute("5", "6")[0], 2)
        code, left, text = self.mute("off")
        self.assertEqual((code, left), (0, None))
        self.assertIn("on again", text)

    def test_test_command_speaks_while_muted_and_says_so(self):
        config.mute(self.home, time.time() + 600)
        with mock.patch.object(main.speech, "speak", return_value=True) as speak, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main.check(self.home), 0)
        self.assertIs(speak.call_args[1]["even_if_muted"], True)
        self.assertIn("Muted until", out.getvalue())

    def test_ci_is_followed_after_a_push_while_muted(self):
        config.mute(self.home, time.time() + 600)
        with mock.patch.object(main.ci, "start") as start:
            self.hook({"hook_event_name": "PostToolUse", "cwd": "/x/api", "tool_name": "Bash",
                       "tool_input": {"command": "git push"}, "tool_response": "   1a2b3c4..5d6e7f8  main -> main"})
        self.assertEqual(start.call_count, 1)

    def test_test_command_can_try_a_voice(self):
        with mock.patch.object(main.speech, "speak", return_value=True) as speak, \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main.check(self.home, "Mark"), 0)
        self.assertEqual(speak.call_args[0][1]["voice"], "Mark")
        self.assertIn("Mark", out.getvalue())

    def test_test_command_fails_when_speech_fails(self):
        with mock.patch.object(main.speech, "speak", return_value=False), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main.check(self.home), 1)


if __name__ == "__main__":
    unittest.main()
