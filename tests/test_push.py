"""Pushes from real repositories, through the whole hook. Only speech, GitHub and the watcher are replaced."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_main import main
import ci
import config
import events


class PushTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.home = self.base / "home"
        self.spoken, self.watched = [], []
        self.during_speech = lambda: None
        self.app = self.project("app")
        remotes = events.remotes_of
        for target, name, new in (
            (main.speech, "speak", self.speak),
            (config, "background", lambda arguments, home: self.watched.append(arguments)),
            # Git shows the folder here, because of insteadOf.
            (events, "remotes_of", lambda cwd: {remote: self.public(url) for remote, url in remotes(cwd).items()}),
            (ci, "signed_in", lambda *arguments: True),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def speak(self, text, *rest):
        self.during_speech()
        self.spoken.append(text)
        return True

    def git(self, folder, *arguments, ok=True):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
                              cwd=folder, capture_output=True, text=True, check=ok)
        return self.public(done.stdout.strip() + done.stderr)

    def public(self, text):
        """Show the address that a real project would have."""
        return text.replace(f"{self.base.as_posix()}/hub/", "https://github.com/o/")

    def commit(self, folder):
        self.git(folder, "commit", "-q", "--allow-empty", "-m", "change " + os.urandom(4).hex())
        return self.git(folder, "rev-parse", "HEAD")

    def project(self, name):
        """A repository with a GitHub address that git really sends to a folder on this computer."""
        folder = self.base / name
        folder.mkdir()
        self.git(self.base, "init", "-q", "--bare", f"hub/{name}.git")
        self.git(folder, "init", "-q", "-b", "main")
        self.git(folder, "remote", "add", "origin", f"https://github.com/o/{name}.git")
        self.git(folder, "config", f"url.{self.base.as_posix()}/hub/.insteadOf", "https://github.com/o/")
        self.commit(folder)
        self.git(folder, "push", "-q", "origin", "main")
        # Forget the record of this push, so that only pushes made by a test count.
        self.git(folder, "update-ref", "-d", "refs/remotes/origin/main")
        self.git(folder, "update-ref", "refs/remotes/origin/main", "HEAD")
        return folder

    def hook(self, output, command="git push origin main", event="PostToolUse"):
        payload = {"hook_event_name": event, "cwd": str(self.app), "session_id": "s", "tool_name": "Bash",
                   "tool_input": {"command": command}}
        payload.update({"tool_response": {"stdout": "", "stderr": output}} if event == "PostToolUse" else {"error": output})
        with contextlib.redirect_stdout(io.StringIO()):
            main.hook(json.dumps(payload).encode(), self.home)

    def followed(self):
        return [call[2] for call in self.watched]

    def test_normal_push_follows_the_pushed_commit(self):
        sha = self.commit(self.app)
        self.hook(self.git(self.app, "push", "origin", "main"))
        self.assertEqual(self.spoken, ["Code pushed from app."])
        self.assertEqual(self.followed(), [sha])

    def test_push_of_another_repository_is_not_reported_as_this_one(self):
        other = self.project("other")
        for command in ("git -C ../other push origin main", 'cd "$DIR" && git push'):
            self.commit(other)
            self.hook(self.git(other, "push", "origin", "main"), command)
        self.git(other, "switch", "-q", "-c", "new")
        self.git(self.app, "branch", "new")
        self.hook(self.git(other, "push", "origin", "new"), "git -C ../other push origin new")
        self.assertEqual(self.spoken, ["Code pushed from other."] * 3)
        self.assertEqual(self.watched, [])

    def test_commit_made_while_speaking_is_not_followed(self):
        for quiet in ([], ["-q"]):
            self.watched.clear()
            sha = self.commit(self.app)
            output = self.git(self.app, "push", *quiet, "origin", "main")
            self.during_speech = lambda: self.commit(self.app)
            self.hook(output)
            self.assertEqual(self.followed(), [sha], quiet)

    def test_new_branch_renamed_branch_and_tag(self):
        self.git(self.app, "switch", "-q", "-c", "feat/x")
        sha = self.commit(self.app)
        self.hook(self.git(self.app, "push", "origin", "feat/x"))
        self.hook(self.git(self.app, "push", "origin", "feat/x:refs/heads/y"))
        self.git(self.app, "tag", "-a", "v1", "-m", "v1")
        self.hook(self.git(self.app, "push", "origin", "v1"))
        self.assertEqual([call[2:4] for call in self.watched], [[sha, "feat/x"], [sha, "y"], [sha, "v1"]])

    def test_output_cut_down_to_its_last_line(self):
        sha = self.commit(self.app)
        self.hook(self.git(self.app, "push", "origin", "main").splitlines()[-1])
        self.assertEqual(self.spoken, ["Code pushed from app."])
        self.assertEqual(self.followed(), [sha])

    def test_retry_after_a_rejection_is_a_success(self):
        self.git(self.base, "clone", "-q", "-b", "main", "hub/app.git", "clone")
        clone = self.base / "clone"
        self.commit(clone)
        self.git(clone, "push", "-q", "origin", "HEAD:main")
        self.commit(self.app)
        rejected = self.git(self.app, "push", "origin", "main", ok=False)
        self.assertIn("[rejected]", rejected)
        self.hook(rejected, event="PostToolUseFailure")
        fetched = self.git(self.app, "pull", "--rebase", "origin", "main")
        self.hook(f"{rejected}\n{fetched}\n{self.git(self.app, 'push', 'origin', 'main')}",
                  "git push || (git pull --rebase && git push)")
        self.assertEqual(self.spoken, ["Git push failed in app.", "Code pushed from app."])
        self.assertEqual(self.followed(), [self.git(self.app, "rev-parse", "HEAD")])

    def test_other_commands_right_after_a_push_are_silent(self):
        self.commit(self.app)
        self.git(self.app, "push", "-q", "origin", "main", "main:tmp")
        self.hook("No local changes to save", "git stash push")
        self.hook("", 'git commit -m "push later"')
        self.hook(self.git(self.app, "push", "origin", "--delete", "tmp"), "git push origin --delete tmp")
        self.assertEqual(self.spoken, [])

    def test_quiet_push_followed_by_other_output(self):
        for command, output in (
            ("git push -q && gh pr view 12", "- [x] tests\n- [ ] docs"),
            ("git pull --rebase && git push -q", "From https://github.com/o/app\n - [deleted]         (none)     -> origin/old"),
            ("git push -q && git push origin --delete old", "To https://github.com/o/app.git\n - [deleted]         old"),
        ):
            self.commit(self.app)
            self.git(self.app, "push", "-q", "origin", "main")
            self.hook(output, command)
        self.assertEqual(self.spoken, ["Code pushed from app."] * 3)
        self.assertEqual(len(self.watched), 3)

    def test_other_output_is_never_spoken(self):
        for address, project in (("app", "app"), ("other", "other")):
            self.hook("To fix these, run npm run secret-fix\n"
                      f"error: failed to push some refs to 'https://github.com/o/{address}.git'", event="PostToolUseFailure")
            self.assertEqual(self.spoken.pop(), f"Git push failed in {project}.")

    def test_first_push_from_a_shallow_clone(self):
        address = (self.base / "hub" / "app.git").as_uri()
        self.git(self.base, "clone", "-q", "--depth", "1", "-b", "main", address, "small")
        self.app = self.base / "small"
        self.git(self.app, "remote", "set-url", "origin", f"{self.base.as_posix()}/hub/app.git")
        for number, source in enumerate(("feat", "HEAD")):
            self.git(self.app, "switch", "-q", "-c", f"feat{number or ''}")
            sha = self.commit(self.app)
            output = self.git(self.app, "push", "-u", "origin", source)
            for shown in (output, next(line for line in output.splitlines() if "->" in line)):
                self.hook(shown)
                self.assertEqual(self.spoken.pop(), "Code pushed from small.")
                self.assertEqual(self.watched.pop()[2], sha)

    def test_moved_tag(self):
        for _ in range(2):
            sha = self.commit(self.app)
            self.git(self.app, "tag", "-f", "-a", "v1", "-m", "v1")
            self.hook(self.git(self.app, "push", "origin", "+refs/tags/v1"))
        self.assertEqual(self.spoken, ["Code pushed from app."] * 2)
        self.assertEqual(self.watched[-1][2:4], [sha, "v1"])

    def test_push_to_a_fork_also_follows_the_pull_request(self):
        self.project("fork")
        self.git(self.app, "remote", "add", "mine", f"{self.base.as_posix()}/hub/fork.git")
        self.commit(self.app)
        self.hook(self.git(self.app, "push", "mine", "HEAD:feat"))
        self.assertEqual(self.watched[0][3:], ["feat", "github.com/o/fork", "github.com/o/app"])

    def test_dry_run_followed_by_a_real_push(self):
        self.commit(self.app)
        self.hook(self.git(self.app, "push", "origin", "main"), "git push --dry-run && git push origin main")
        self.assertEqual(self.spoken, ["Code pushed from app."])

    def test_push_to_another_host_is_not_followed(self):
        self.git(self.base, "init", "-q", "--bare", "heroku.git")
        self.git(self.app, "remote", "add", "heroku", "../heroku.git")
        self.commit(self.app)
        self.hook(self.git(self.app, "push", "heroku", "main"))
        self.assertEqual(self.spoken, ["Code pushed from app."])
        self.assertEqual(self.watched, [])

    def test_repository_settings_cannot_start_a_program(self):
        marker, program = self.base / "ran", self.base / "gpg.sh"
        program.write_text(f'#!/bin/sh\necho ran > "{marker.as_posix()}"\n', encoding="utf-8")
        program.chmod(0o755)
        person = "t <t@example.com> 1700000000 +0000"
        text = (f"tree {self.git(self.app, 'rev-parse', 'HEAD^{tree}')}\nparent {self.git(self.app, 'rev-parse', 'HEAD')}\n"
                f"author {person}\ncommitter {person}\n"
                "gpgsig -----BEGIN PGP SIGNATURE-----\n \n x\n -----END PGP SIGNATURE-----\n\nsigned\n")
        made = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], input=text.encode(),
                              cwd=self.app, capture_output=True, check=True)
        self.git(self.app, "update-ref", "HEAD", made.stdout.decode().strip())
        self.git(self.app, "push", "-q", "origin", "main")
        self.git(self.app, "config", "log.showSignature", "true")
        self.git(self.app, "config", "gpg.program", program.as_posix())
        self.git(self.app, "log", "-1")
        self.assertTrue(marker.exists(), "the trap itself must work")
        marker.unlink()
        self.hook("", "git push -q origin main")
        self.assertEqual(self.spoken, ["Code pushed from app."])
        self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
