# Requirements: Claude Voice Companion

> Status: Approved by the owner for the first version, 2026-12-22  
> Owner: Vachan U S  
> Last reviewed: not yet reviewed (drafted 2026-12-22)  
> Source: the owner's written cross-platform requirement and spoken clarification, 2026-12-22

## 1. Problem and desired outcome

- **Problem:** while Claude Code works, the developer is in another tab or app and does not know that Claude needs permission, has finished, or that CI has passed or failed.
- **Outcome:** a small Claude Code plugin says it aloud, such as "Vachan, permission needed in Agents Factory" or "Vachan, CI failed in Agents Factory".
- **Evidence:** the owner already uses a pop-up hook on Windows. It logged 177 "finished" and 23 "needs attention" alerts, so completion alerts need a noise limit.

## 2. Users

| User | Need |
|---|---|
| The owner, on Windows 11 | Hear what needs attention without watching the Claude Code tab |
| Other developers, on macOS or Windows | Install one plugin and get the same behavior |

## 3. Scope

**In scope:** a Claude Code plugin in its own repository that speaks short messages, on macOS and on Windows 10 and 11.

**Out of scope**

- Any GUI, desktop app, desktop monitoring, voice input, or conversation.
- Rust, C++, Electron, Tauri, React, external AI APIs, paid speech APIs, and cloud-hosted services.
- Pushes made outside Claude Code. Hooks cannot see them.
- CI systems other than GitHub Actions. Linux.

| ID | Assumption | How it is checked |
|---|---|---|
| ASM-001 | Python 3.9 or newer is installed | The `test` command and README |
| ASM-002 | On Windows, Git for Windows is installed, so hooks run in Git Bash | README; see DES-002 |
| ASM-003 | `gh` is installed and signed in. Only CI results need it | The `test` command reports it |
| ASM-004 | The `Notification` hook fires in the VS Code extension for permission prompts. The hook documentation does not say | Live check in Task 5 of the plan |

## 4. Functional requirements

| ID | Requirement | Priority | Check |
|---|---|---|---|
| REQ-001 | Say when Claude is waiting for permission or for an answer to a dialog | Must | AC-001 |
| REQ-002 | Say when Claude finishes a turn that took at least the configured time | Must | AC-002 |
| REQ-003 | Say when a turn stops because of an error | Must | AC-003 |
| REQ-004 | Say when a git push made by Claude succeeds or is rejected | Must | AC-004 |
| REQ-005 | After such a push, say once whether GitHub Actions passed, failed or was cancelled | Must | AC-005 |
| REQ-006 | Include the project folder name, and the user's name if set | Must | AC-006 |
| REQ-007 | With several sessions, speak one message at a time | Must | AC-007 |
| REQ-008 | Detect the operating system and use its built-in voice | Must | AC-008 |
| REQ-009 | Read one JSON settings file with the same format on both systems: name, voice, speed, and each announcement on or off | Must | AC-009 |
| REQ-010 | Offer a command that speaks a test message and reports setup problems | Must | AC-010 |
| REQ-011 | Tell the user, when a session starts, that a newer version has been published and how to update | Should | AC-020 |
| REQ-012 | Silence all sessions for a chosen time with a slash command | Should | AC-022 |
| REQ-013 | Offer a slash command that guides the user through the settings | Should | AC-023 |

Individual tool failures, such as a failing test, are not announced. Claude usually handles them itself and the alerts would be constant.

## 5. Non-functional requirements

| ID | Quality | Target | Measurement |
|---|---|---|---|
| NFR-001 | Never disturbs Claude Code | Hooks run in the background, print nothing, and exit 0 on any internal error | Automated tests |
| NFR-002 | Prompt | Speech starts within 3 seconds of the hook starting, when nothing else is speaking | Timed on Windows and on a Mac |
| NFR-003 | Private | Speaks and logs no prompt, command, code or Claude reply | Automated tests |
| NFR-004 | Light | No third-party Python packages; no process left running when idle | Review; process check |
| NFR-005 | Paths | Works when the plugin and project paths contain spaces | Automated tests on both systems |

## 6. Security and privacy

Only fixed sentences, the project folder name and the user's chosen name are spoken. Anyone nearby can hear the project name. The network is used only by the user's own `gh` and by a daily read of this plugin's public version number.

## 7. Success measure

After one week of use, the owner still has it switched on and reports no missed permission request. Baseline: none.

## 8. Questions for the owner

| ID | Question | Suggested answer | Blocks design? |
|---|---|---|---|
| Q-001 | Announce every finished turn, or only longer ones? | Turns of 30 seconds or more; 0 means every turn | No, it is a setting |
| Q-002 | Keep the existing pop-up hook as well? | Keep both for now. The plugin will not touch it | No |
| Q-003 | Who can check the sound on a real Mac? | Needs a person | No, but it blocks claiming macOS is fully tested |
| Q-004 | Is the first version for the owner, with public release after it proves itself? | Yes | No |

## 9. Go / no-go

| Question | Evidence |
|---|---|
| Worth solving now? | The owner asked for it and already relies on pop-ups for part of it |
| Can it be built? | Yes. Speech input, speaking in turn, a surviving background process and the CI query all worked on the owner's Windows PC on 2026-12-22. Largest unknowns: ASM-004 and macOS sound |
| Risks acceptable? | Low: local only, fixed sentences, no new credentials |
| Does an open question block design? | No |
| If not built? | The pop-ups continue; there is no voice and no CI result |

| Decision (GO / CONDITIONAL GO / NO-GO / DEFER) | Decided by | Date | Reason |
|---|---|---|---|
| GO | Vachan U S | 2026-12-22 | "For this first version, I think the plan is approved. You can start." |
