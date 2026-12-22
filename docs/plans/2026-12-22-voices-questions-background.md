# Implementation plan: better voices, Claude's questions, background work

> Requirements: REQ-001, REQ-002 and REQ-008, extended by the owner's request of 2026-12-22  
> Owner: Vachan U S  
> Status: In progress. The owner approved these three items and asked for plan, build, verify, fix, pull request  
> Branch: `feat/voices-questions-background`

## 1. Goal

1. **Voices:** on Windows, use the newer built-in speech system, which offers more voices.
2. **Questions:** say when Claude asks the user to choose an option.
3. **Background work:** do not say only "finished" while background work is still running.

Out of scope: downloaded or online voices, macOS voice changes, quiet hours, CI after merges.

## 2. Decisions

| ID | Decision | Why |
|---|---|---|
| DES-013 | Windows uses `Windows.Media.SpeechSynthesis` first, and `System.Speech` if that fails or only the old system has the chosen voice | On the owner's PC it has five voices instead of two, and follows the voice chosen in Windows Settings. The fallback keeps old settings working |
| DES-014 | A voice can be written as listed or without "Microsoft" and "Desktop". `companion test <voice>` lets the user hear one | Easier to choose by listening; `"Microsoft Zira Desktop"` still works |
| DES-015 | `PreToolUse` for `AskUserQuestion` says "Claude has a question". A `permission_prompt` in the same session within 20 seconds is then skipped | There is no notification type for these questions. VS Code may send a permission notification 6 seconds later for the same dialog |
| DES-016 | If `Stop` lists background tasks, say "Claude finished in {project}, but background work is still running." | Silence would hide every finished turn while something like a development server runs |

## 3. Tasks

Each starts with a failing test, and ends with the full suite passing and a commit.

### Task 1: Questions and background work

- Covers: AC-016, AC-017
- Files: `companion/events.py`, `hooks/hooks.json`, `tests/test_events.py`, `tests/test_plugin.py`
- [x] Tests: the question sentence; the following permission message is skipped, but not after 20 seconds or in another session; the question's text is never used; `Stop` with and without background tasks
- [x] Implement, run the suite, commit

### Task 2: Newer Windows voices

- Covers: AC-018, AC-019
- Files: `companion/speech.py`, `companion/__main__.py`, `tests/test_speech.py`, `tests/test_main.py`
- [x] Tests: every listed voice creates audio; short and old names work; the old system is used if the new one fails; `test <voice>` uses that voice
- [x] Implement, run the suite, commit

### Task 3: Documents, review and pull request

- [x] Update the README and specification; set version 0.2.0 so installed copies update
- [x] Review the whole change, fix what it finds, and run the suite again
- [ ] Open the pull request; check that Windows and macOS CI pass

## 4. Acceptance criteria

| ID | Criterion |
|---|---|
| AC-016 | A question is announced once, without its text |
| AC-017 | The finished message mentions background work only when some is running |
| AC-018 | All voices from both Windows speech systems are listed and can speak; an unknown one still falls back |
| AC-019 | If the newer system fails, the older one speaks |

## 5. Progress log

| Date | Task | State | Evidence |
|---|---|---|---|
| 2026-12-22 | Tasks 1 and 2 | Done | 71 tests pass on Windows 11, Python 3.14; Heera and Mark heard through the speakers |
| 2026-12-22 | Review | Done | Found that a permission request soon after an answered question was skipped; fixed with tests |
