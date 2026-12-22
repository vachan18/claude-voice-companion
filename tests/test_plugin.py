import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import ROOT


def shell():
    """The shell Claude Code uses for hooks: sh, or Git Bash on Windows (not the WSL bash)."""
    if sys.platform != "win32":
        return "/bin/sh"
    git = Path(shutil.which("git"))
    for parent in git.parents:
        if (parent / "bin" / "bash.exe").exists():
            return str(parent / "bin" / "bash.exe")
    raise AssertionError("Git Bash was not found")


def hooks():
    data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    return {event: [hook for group in groups for hook in group["hooks"]] for event, groups in data.items()}


class PluginTest(unittest.TestCase):
    def test_every_event_is_connected_in_the_background(self):
        self.assertEqual(set(hooks()), {
            "Notification", "UserPromptSubmit", "Stop", "StopFailure", "PostToolUse", "PostToolUseFailure",
            "PreToolUse", "SessionStart"})
        for event, entries in hooks().items():
            for entry in entries:
                if event == "SessionStart":  # Only a normal hook can show text, so it must be quick.
                    self.assertNotIn("async", entry)
                    self.assertLessEqual(entry["timeout"], 5)
                else:
                    self.assertIs(entry["async"], True, event)

    def test_answered_questions_reach_the_plugin(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        for event in ("PreToolUse", "PostToolUse", "PostToolUseFailure"):
            (group,) = [group for group in data[event] if group["matcher"] == "AskUserQuestion"]
            self.assertNotIn("if", group["hooks"][0], event)

    def test_each_event_reaches_the_right_command(self):
        data = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        # One group for each tool: a version of Claude Code that ignores "if" must not run a command twice.
        tools = [("Bash", "Bash(*push*)"), ("PowerShell", "PowerShell(*push*)"), ("AskUserQuestion", None)]
        self.assertEqual({event: [(group.get("matcher"), hook.get("if")) for group in groups for hook in group["hooks"]]
                          for event, groups in data.items()}, {
            "Notification": [("permission_prompt|elicitation_dialog", None)], "UserPromptSubmit": [(None, None)],
            "Stop": [(None, None)], "StopFailure": [(None, None)], "PostToolUse": tools, "PostToolUseFailure": tools,
            "PreToolUse": [("AskUserQuestion", None)], "SessionStart": [("startup|resume", None)]})
        for event, entries in hooks().items():
            end = "update" if event == "SessionStart" else "hook"
            for entry in entries:
                for part in entry["command"].split(" || "):
                    self.assertEqual(part.split()[-1], end, event)

    def test_slash_commands_use_real_commands_of_the_plugin(self):
        folders = {path.parent.name: path.read_text(encoding="utf-8") for path in ROOT.glob("skills/*/SKILL.md")}
        self.assertEqual(set(folders), {"setup", "mute"})
        used = {}
        for name, text in folders.items():
            _, top, body = text.split("---\n", 2)
            self.assertIn("disable-model-invocation: true", top)  # Only the user starts these.
            used[name] = set(re.findall(r'python3 "\$\{CLAUDE_PLUGIN_ROOT\}/companion" (\w+)', body))
            for command in used[name]:  # Allowed without a question, with either name of Python.
                for python in ("python3", "python"):
                    self.assertIn(f'Bash({python} "${{CLAUDE_PLUGIN_ROOT}}/companion" {command}', top)
        self.assertEqual(used, {"setup": {"test", "voices"}, "mute": {"mute"}})

    def test_marketplace_lists_the_plugin(self):
        folder = ROOT / ".claude-plugin"
        plugin = json.loads((folder / "plugin.json").read_text(encoding="utf-8"))
        market = json.loads((folder / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual([entry["name"] for entry in market["plugins"]], [plugin["name"]])

    def test_real_hook_command_works_from_a_folder_with_spaces(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "my plugins" / "voice companion"
            home = Path(folder) / "my home"
            shutil.copytree(ROOT / "companion", root / "companion")
            command = hooks()["UserPromptSubmit"][0]["command"].replace("${CLAUDE_PLUGIN_ROOT}", str(root))
            result = subprocess.run(
                [shell(), "-c", command], input=b'{"hook_event_name": "UserPromptSubmit", "session_id": "s"}',
                capture_output=True, env={**os.environ, "VOICE_COMPANION_HOME": str(home)},
            )
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"", b""))
            self.assertEqual(len(list((home / "sessions").iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
