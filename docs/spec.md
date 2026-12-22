# Specification: Claude Voice Companion

> Status: Approved for the first version by the owner, 2026-12-22  
> Owner: Vachan U S  
> Requirements: [requirements.md](requirements.md)

## 1. How it works

```mermaid
flowchart LR
  A[Claude Code hook] --> B[events.py: choose the sentence]
  B --> C[speech.py: wait for its turn, then speak]
  C --> D[macOS: say]
  C --> E[Windows: Media.SpeechSynthesis, else System.Speech]
  B -->|after a push| F[ci.py: background watcher]
  F -->|gh run list| G[GitHub Actions]
  F --> C
```

There is no permanent service. Each hook starts Python, speaks, and exits. The CI watcher lives only until CI ends.

| File | Job | Knows about the OS? |
|---|---|---|
| `companion/__main__.py` | Commands `hook`, `test`, `voices`, `mute`, `update`, and `watch` and `say-update` for its own use | No |
| `companion/config.py` | Read settings, write the log, locks, start other programs | Only for locks and background processes |
| `companion/events.py` | Turn hook JSON into a sentence or nothing | No |
| `companion/speech.py` | macOS and Windows voices, one message at a time | Yes |
| `companion/ci.py` | Check GitHub Actions for a pushed commit | No |
| `companion/updates.py` | Check for a newer version of the plugin | No |

## 2. Decisions

| ID | Proposed decision | Why | Rejected |
|---|---|---|---|
| DES-001 | A separate plugin and repository, with its own marketplace file | Different product, release cycle and tests from Agent Factory | Inside the `agent-factory` plugin: every skills user would get speech |
| DES-002 | Start hooks with `python3 "<plugin>/companion" hook \|\| python "<plugin>/companion" hook` in Git Bash or `sh` | On Windows `python3` can be missing or a Store placeholder. The program always exits 0, so the second part runs only if `python3` cannot start | A fixed `python` or `python3`: each is missing on some machines. Windows PowerShell 5.1 does not support `\|\|`, hence ASM-002 |
| DES-003 | All hooks except `SessionStart` (DES-018) use `async: true` | Speech never delays Claude | Normal hooks: Claude waits for speech |
| DES-004 | Use `Notification` for permission prompts | In terminals it waits about 6 seconds without typing, so it stays quiet if you are there | `PermissionRequest`: kept as the fallback if ASM-004 fails |
| DES-005 | Save the time of each prompt; at `Stop`, speak only after `min_turn_seconds` (30) | 177 "finished" alerts in the existing log | Announcing every turn; set 0 to get this |
| DES-006 | One operating-system file lock around speech. A message that waits over 60 seconds is dropped and logged | No overlap and no queue service. The OS frees the lock if a process dies. Order between waiting messages is not guaranteed | A queue service: a permanent process to manage |
| DES-007 | Send the sentence to the voice program through standard input | Names with quotes or `$()` cannot become commands | Putting text into the command line |
| DES-008 | Recognize a push from git's output (`old..new  main -> main`) or, if it printed none, from git's record of a push of the current branch while the command ran | `git push -q` prints nothing: 152 of 182 real pushes in the owner's history. `echo "git push"`, dry runs and "Everything up-to-date" stay silent | Matching the command only |
| DES-009 | A detached watcher runs `gh run list` for the pushed commit, branch or tag, and repository every 15 seconds | Covers all workflows for that push and survives the hook ending. The same commit can have older results on another branch | `gh run watch`: follows one run only |
| DES-010 | Settings, state and log in `~/.claude/voice-companion/` | Same path form on both systems; survives plugin updates | Plugin options: not a shared JSON file as required |
| DES-011 | Announce errors from `StopFailure` only, plus failed pushes | The turn has really stopped and needs the user | `PostToolUseFailure` for every tool: constant alerts for problems Claude fixes itself |
| DES-012 | One `test` command speaks and reports the setup | A silent plugin is otherwise hard to diagnose | Reporting problems from hooks: they must print nothing |
| DES-013 | On Windows, use `Windows.Media.SpeechSynthesis`, and `System.Speech` if it fails or lacks the chosen voice | Five voices instead of two on the owner's PC, and it follows the voice chosen in Windows Settings | `System.Speech` only: David and Zira |
| DES-014 | Accept voice names without "Microsoft" or "Desktop"; `companion test <voice>` plays one | Easier to choose by listening | Exact names only |
| DES-015 | Announce `AskUserQuestion` from `PreToolUse`; until it is answered, skip a `permission_prompt` in that session for up to 20 seconds | These questions have no notification type, and VS Code may send a permission notification for the same dialog | Waiting for a notification: may never come |
| DES-016 | Say that background work is still running when `Stop` lists any | The turn is over but the work is not | Silence: a development server would hide every finished turn |
| DES-017 | At session start, at most once a day, read `version` from `plugin.json` on the repository's main branch with `curl` and a 2-second limit | That is the version Claude Code installs. `curl` comes with both systems, and its limit covers a missing network | GitHub releases: can differ from what is installed. Relying on auto-update: off by default for third-party plugins |
| DES-018 | Show the notice from a normal (not background) hook in every session until updated; say it aloud once per version | Claude Code does not show the user messages from background hooks | Updating without asking: the user should decide |
| DES-019 | Take the pushed commit from what git printed or recorded, before speaking. If this project does not know the commit, name the repository that git printed and do not follow CI | A branch name alone can mean another project's branch, or a newer commit made while speaking | Resolving the branch name later: announced results of commits that were not pushed |
| DES-020 | `mute` saves an end time of at most 24 hours. It is checked just before speaking, except for the `test` command | Also silences messages that are already waiting, and cannot be forgotten. CI is still followed, so a result after the mute is heard | Setting `enabled` to false: stays off until someone remembers, and stops following CI |
| DES-021 | `/voice-companion:setup` and `/voice-companion:mute` are skills that only the user can start. Setup lets Claude edit `config.json` and checks the result with `test` | Claude can ask, understand "an hour", and keep other settings; the program needs no code for writing settings | A `set` command: more code for the same result |
| DES-022 | The shell hooks have the filter `"if": "Bash(*push*)"`, and the same for PowerShell, each in a group of its own | Python no longer starts, about 0.3 s, for every other command. The filter also lets commands through that it cannot read. In real sessions it kept all of 12 kinds of push commands, such as with `bash -c`, `timeout`, `if` or `git -C` | `Bash(git push *)`: misses `git -C <folder> push` and `bash -c "git push"`. One group for all tools: a version that ignores `if` would announce a push twice |

## 3. Hook events and sentences

`{name}` and its comma are left out when no name is set.

| Hook | Condition | Sentence |
|---|---|---|
| `Notification` | `permission_prompt` | "{name}, permission needed in {project}." |
| `Notification` | `elicitation_dialog` | "{name}, Claude has a question in {project}." |
| `PreToolUse` (AskUserQuestion) | always | "{name}, Claude has a question in {project}." |
| `SessionStart` (startup, resume) | a newer version exists | "{name}, Voice Companion version 0.3.0 is available." and the update commands on screen |
| `UserPromptSubmit` | always | Nothing. Saves the start time |
| `Stop` | turn was long enough | "{name}, Claude finished in {project}." |
| `Stop` | long enough, with background tasks | "{name}, Claude finished in {project}, but background work is still running." |
| `StopFailure` | always; rate limit has its own wording | "{name}, Claude stopped with an error in {project}." / "{name}, Claude hit a rate limit in {project}." |
| `PostToolUse` (Bash, PowerShell) | git output shows a completed push | "{name}, code pushed from {project}." Then starts the watcher |
| `PostToolUse` and `PostToolUseFailure` | git output shows a rejected or failed push | "{name}, git push failed in {project}." |

CI: "{name}, CI passed in {project}." / "CI failed" / "CI was cancelled".

`idle_prompt` is not used because it repeats the finished message. If no start time was saved, `Stop` speaks.

## 4. Settings

`~/.claude/voice-companion/config.json`. A missing file or key uses the default.

```json
{
  "enabled": true,
  "name": "",
  "voice": "",
  "speed": "normal",
  "min_turn_seconds": 30,
  "announce": {
    "permission": true, "finished": true, "error": true, "push": true, "ci": true, "update": true
  }
}
```

| `speed` | macOS `say -r` | Windows, newer system | Windows, older system |
|---|---|---|---|
| `slow` | 140 | 0.8 | -3 |
| `normal` | 180 | 1.0 | 0 |
| `fast` | 230 | 1.3 | 3 |

An empty `voice` uses the system default. An unknown voice falls back to the default and is logged. Invalid JSON uses all defaults and is logged, except that speech stays off if the file says `"enabled": false`; `test` shows the problem.

## 5. CI watcher rules

1. Take the commit, the branch or tag, and the repository from the push (DES-019). Ask GitHub about exactly these, and about pull request runs for that commit in the project's other GitHub remotes, because a fork's pull request is checked in the original repository. The folder is not needed after that, so the project folder may be deleted meanwhile.
2. Lock on these three, so one push has one watcher.
3. If no run appears within 2 minutes, end silently: the project may have no Actions.
4. Any run that ends as `failure`, `timed_out`, `startup_failure` or `action_required`: say failed at once and end.
5. All runs complete in two checks in a row: say cancelled if any was cancelled, unknown (rule 6) if GitHub marked any as stale, and otherwise passed. End silently if every run was skipped, or if runs were cancelled and the newest run on the branch is for another commit: a newer push replaced this one.
6. End after 60 minutes, or after 5 minutes of `gh` errors in a row, and say "I could not get the CI result for {project}."
7. If `gh` is missing or signed out, or the push did not go to GitHub, log it and do not start.

A `cd <folder>` at the start of the command is followed, for the project name and for CI: 140 of the same 182 pushes begin that way.

**Known limits:** quiet pushes can be missed after `git -C <folder>`, after a `cd` later in the command or one using a variable, and for a tag or a branch that is not checked out. If one command pushes several branches or tags, CI is followed for the first.

## 6. Failures and safety

- Any internal error is logged by type and the hook exits 0 with no output. Standard output matters: text printed by `UserPromptSubmit` would enter Claude's context.
- Speech is stopped after 30 seconds. `gh` and `git` calls have a 20-second limit.
- Programs are started with argument lists, never through a shell.
- The git checks after a push never verify signatures, because a project's own git settings choose the program for that.
- The log holds event names, error types and why an announcement stayed silent, never commands or messages. It is trimmed to 200 lines.
- Hook JSON is untrusted. Only one folder name is used, that of the repository around `cwd` or else the last one in `cwd`, without control characters and cut to 60 characters.

**Undo:** set `"enabled": false`, or uninstall the plugin and delete `~/.claude/voice-companion/`.

## 7. Evidence

| Checked on the owner's Windows 11 PC, 2026-12-22 | Result |
|---|---|
| System.Speech through `powershell.exe`, text by standard input with quotes, `$()`, backticks and an accent; script folder with spaces; audio sent to null | Worked, 0.46 s |
| Installed voices | David and Zira |
| Four processes sharing the lock | No overlap |
| Background process after its parent exits | Survived, when started from a normal shell. It also survived the plugin's real hook command and spoke the CI result of a real commit |
| `gh run list --commit` | Returned all three runs of a commit, 1.2 s |

Hook facts come from the [hooks reference](https://code.claude.com/docs/en/hooks) and [plugins reference](https://code.claude.com/docs/en/plugins-reference). The field names used match the reference's own examples for `Stop`, `StopFailure`, `PostToolUse` and `PostToolUseFailure`. Events from a real session are still to be checked (Task 5). On macOS, the automated tests create real speech, but nobody has listened to it yet.

## 8. Acceptance criteria

| Requirement | Decision | Criterion | Test |
|---|---|---|---|
| REQ-001 | DES-004 | AC-001: both notification types give their sentence; others give nothing | TEST-001: `test_events`, live |
| REQ-002 | DES-005 | AC-002: a 31 s turn speaks, a 29 s turn does not, and 0 always speaks | TEST-002: `test_events` |
| REQ-003 | DES-011 | AC-003: `StopFailure` gives the error or rate-limit sentence | TEST-003: `test_events` |
| REQ-004 | DES-008 | AC-004: new, updated and forced pushes speak; echo, dry run and up-to-date do not; rejection says failed | TEST-004: `test_events` |
| REQ-005 | DES-009 | AC-005: each rule in section 5 gives one correct result | TEST-005: `test_ci` with a fake `gh`, live |
| REQ-006 | DES-010 | AC-006: project included; name included only when set | TEST-006: `test_events` |
| REQ-007 | DES-006 | AC-007: four simultaneous messages do not overlap | TEST-007: `test_speech` |
| REQ-008 | DES-007 | AC-008: each system creates a real audio file with its own voice; special characters do not run | TEST-008: `test_speech` on both CI systems |
| REQ-009 | DES-010 | AC-009: missing, partial and invalid files work; each switch silences its announcement | TEST-009: `test_config`, `test_events` |
| REQ-010 | DES-012 | AC-010: `test` speaks and reports Python, voice, settings and `gh` | TEST-010: `test_main`, live |
| NFR-001 | DES-003 | AC-011: bad input gives exit 0 and no output; every hook except `SessionStart` is async | TEST-011: `test_main`, `test_plugin` |
| NFR-002 | DES-003 | AC-012: speech starts within 3 s | TEST-012: Timed live on each system |
| NFR-003 | DES-010 | AC-013: a marker word in the prompt, command and reply is never spoken or logged | TEST-013: `test_main` |
| NFR-004 | DES-006 | AC-014: standard library only; no process remains when idle | TEST-014: Review, live |
| NFR-005 | DES-002 | AC-015: the real hook command works from a folder with spaces | TEST-015: `test_plugin` on both CI systems |
| REQ-001 | DES-015 | AC-016: a question is announced once, without its text | TEST-016: `test_events` |
| REQ-002 | DES-016 | AC-017: background work is mentioned only when some is running | TEST-017: `test_events` |
| REQ-008 | DES-013 | AC-018: every listed voice can speak; an unknown one falls back | TEST-018: `test_speech` on both CI systems |
| REQ-008 | DES-013 | AC-019: if the newer Windows system fails, the older one speaks | TEST-019: `test_speech` |
| REQ-011 | DES-017 | AC-020: a newer version is shown with its commands and spoken once; failures, older versions and the off switch are silent | TEST-020: `test_updates`, live |
| REQ-004 | DES-019 | AC-021: a push of another project is not announced as this one, and CI is followed for exactly the pushed commit | TEST-021: `test_push` with real repositories |
| REQ-012 | DES-020 | AC-022: muted messages are dropped, also waiting ones; the mute ends by time, by `off` and if its file is damaged | TEST-022: `test_config`, `test_speech`, `test_main` |
| REQ-013 | DES-021 | AC-023: both slash commands call real commands of the plugin | TEST-023: `test_plugin`, live |

## 9. Rollout

1. Done: the owner uses it on Windows.
2. Done: the repository is public, with releases since 0.3.1.
3. Open: someone confirms the sound on a Mac, and permission messages in the VS Code extension.
4. Open: add it to Agent Factory's marketplace. This needs the owner's approval.
