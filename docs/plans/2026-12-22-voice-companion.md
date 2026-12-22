# Implementation plan: Claude Voice Companion

> Specification: [spec.md](../spec.md)  
> Owner: Vachan U S  
> Status: In progress. Approved by the owner, 2026-12-22  
> Branch: `main` for the first commit, then `feat/voice-companion`

**For whoever runs this plan:** work in order, tick a step when its result is checked, and add a progress-log row after each task. Record any deviation in section 6.

## 1. Goal

A Claude Code plugin that speaks permission, finished, error, push and CI messages on macOS and Windows, using only the Python standard library.

Fixed decisions are DES-001 to DES-012, the sentences in section 3, the settings in section 4 and the CI rules in section 5 of the specification.

## 2. File map

| File | Responsibility |
|---|---|
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Plugin details; lets the repository be installed |
| `hooks/hooks.json` | Connects the six hook events to `companion hook` |
| `companion/__main__.py`, `config.py`, `events.py`, `speech.py`, `ci.py` | See specification section 1 |
| `tests/test_config.py`, `test_events.py`, `test_speech.py`, `test_ci.py`, `test_main.py`, `test_plugin.py` | One test file per part |
| `.github/workflows/test.yml` | Tests on `windows-latest` and `macos-latest`, Python 3.9 and 3.14 |
| `README.md`, `LICENSE`, `.gitignore` | Install, settings, troubleshooting for each system; MIT |

## 3. Tasks

Full test command, from the project root: `python -m unittest discover -s tests -t . -v` (`python3` on macOS).
Each task ends with that command passing and a commit.

### Task 1: Settings and sentences

- Covers: AC-001, AC-002, AC-003, AC-004, AC-006, AC-009
- Depends on: none
- Files: create `companion/config.py`, `companion/events.py`, `tests/test_config.py`, `tests/test_events.py`, `.gitignore`, `LICENSE`
- Interface: `config.load(home: Path) -> dict`; `config.log(home: Path, text: str) -> None`; `events.sentence(payload: dict, settings: dict, home: Path, now: float) -> Optional[str]`; `events.pushed_ref(payload: dict) -> Optional[str]`

- [ ] Run `git init -b main`, commit the documents, and create the branch
- [ ] Write tests for missing, partial and invalid settings; every row of the sentence table; turns of 29 s, 31 s and with a limit of 0; new, updated, forced, rejected, dry-run, echoed and up-to-date pushes
- [ ] Run the tests. Expect import errors because the modules do not exist
- [ ] Implement both modules; run the tests; expect a pass
- [ ] Commit: `Add settings and event sentences`

Done when: every row of the sentence table is proven without any speech or OS-specific code.

### Task 2: Speech on both systems

- Covers: AC-007, AC-008
- Depends on: Task 1
- Files: create `companion/speech.py`, `tests/test_speech.py`, `.github/workflows/test.yml`
- Interface: `speech.speak(text: str, settings: dict, home: Path, output: Optional[Path] = None) -> bool`; `speech.voices() -> list`. `output` writes an audio file instead of using the speakers

- [ ] Write tests: a real audio file over 1 KB is created; an unknown voice still works; text with quotes, `$()` and backticks runs nothing; four processes do not overlap
- [ ] Run them. Expect import errors
- [ ] Implement: `say -f -` on macOS; `powershell.exe` with System.Speech on Windows; `fcntl` or `msvcrt` lock
- [ ] Run the tests on Windows; expect a pass. macOS runs in CI after the repository is published
- [ ] Commit: `Add macOS and Windows speech`

Done when: the tests create speech files on Windows, and the same tests are set up for macOS.

### Task 3: Plugin and commands

- Covers: AC-010, AC-011, AC-013, AC-015
- Depends on: Tasks 1 and 2
- Files: create `companion/__main__.py`, `hooks/hooks.json`, both `.claude-plugin` files, `tests/test_main.py`, `tests/test_plugin.py`
- Interface: `python companion hook|test|voices`

- [ ] Write tests: bad JSON gives exit 0 and no output; the marker word never appears in speech or the log; every hook is async; the exact command in `hooks.json` works from a copy in a folder with spaces
- [ ] Run them. Expect failures because the files do not exist
- [ ] Implement; run the tests; expect a pass
- [ ] Run `claude plugin validate .`; expect `Validation passed`
- [ ] Commit: `Connect the plugin hooks`

Done when: the plugin validates, and `python companion test` speaks and reports the setup.

### Task 4: CI results

- Covers: AC-005
- Depends on: Task 3
- Files: create `companion/ci.py`, `tests/test_ci.py`; modify `companion/__main__.py`
- Interface: `ci.start(cwd: str, ref: str, home: Path) -> None`; `ci.result(checks: Iterable[Optional[list]]) -> Optional[str]`, which returns `passed`, `failed`, `cancelled`, `unknown` or `None`; command `companion watch <cwd> <sha>`

- [ ] Write tests with a fake `gh` and no real waiting: passed, failed early, cancelled, late second workflow, no runs, 5 errors, time limit, `gh` missing, two watchers for one commit
- [ ] Run them. Expect import errors
- [ ] Implement; run the tests; expect a pass
- [ ] Commit: `Announce GitHub Actions results`

Done when: each rule in specification section 5 has a passing test.

### Task 5: Live check and README

- Covers: AC-012, AC-014, and live checks for AC-001, AC-005 and AC-010
- Depends on: Task 4
- Files: create `README.md`; modify earlier files only to fix what this finds

- [ ] Load the plugin in a terminal with `claude --plugin-dir <path>` and capture the field names of each real hook. Record names only, not contents
- [ ] In the terminal and in VS Code, trigger a permission prompt. If VS Code gives no `Notification`, use `PermissionRequest` as in DES-004 and record it in section 6
- [ ] Check a long and a short turn, two sessions at once, and another app in front
- [ ] With the owner's approval of the repository to use, push a commit. Check that the watcher outlives the hook and speaks the result
- [ ] Time the delay before speech. After CI ends, check that no `companion` process remains
- [ ] Write install, start, settings and troubleshooting steps for macOS and Windows separately, and say what was not tested
- [ ] Commit: `Document installation and live checks`

Done when: each live check has a result in the progress log. Mac checks stay "Not run" until a person does them.

## 4. Final checks

| Check | Command or evidence | Result |
|---|---|---|
| AC-001 to AC-015 | Tests and live results above | Not run |
| Tests on Windows | `python -m unittest discover -s tests -t . -v` | Not run |
| Tests on macOS | GitHub Actions `macos-latest` | Not run |
| Sound on a real Mac | A person, using `python3 companion test` | Not run |
| Plugin format | `claude plugin validate .` | Not run |

## 5. Progress log

| Date | Task | State | Evidence | Notes |
|---|---|---|---|---|
| 2026-12-22 | Tasks 1 to 4 | Done | 60 tests pass on Windows, Python 3.14; `claude plugin validate .` passes | A test found that a CI start failure also lost the push message; fixed |
| 2026-12-22 | Task 5 | In progress | A push event sent through the real hook command spoke, then spoke the real CI result 20 s later | Sessions with real hooks, VS Code and macOS: not run |

## 6. Open questions and deviations

| Item | Decision | Decided by | Date |
|---|---|---|---|
| Publishing to GitHub, which macOS CI needs | Open | Owner | |
| Q-001 to Q-004 in the requirements | Suggested answers used, with the plan approval | Owner | 2026-12-22 |
| Plugin is named `voice-companion`, not `claude-voice-companion` | `claude plugin validate` rejects names starting with `claude-` | Builder, required by the tool | 2026-12-22 |
| Tests run with `-t .` added | Needed so the test folder can share its path setup | Builder | 2026-12-22 |
| `Stop` restarts the turn timer | Other plugins' Stop hooks make Claude stop twice; this avoids a repeated message | Builder | 2026-12-22 |
| Quiet pushes and a leading `cd` are handled | The owner's history showed most real pushes would have been missed | Builder | 2026-12-22 |
