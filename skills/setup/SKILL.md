---
name: setup
description: Set up Voice Companion's name, voice and messages, and play a test
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/companion" test), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/companion" test *), Bash(python3 "${CLAUDE_PLUGIN_ROOT}/companion" voices), Bash(python "${CLAUDE_PLUGIN_ROOT}/companion" test), Bash(python "${CLAUDE_PLUGIN_ROOT}/companion" test *), Bash(python "${CLAUDE_PLUGIN_ROOT}/companion" voices)
---

Help the user set up Voice Companion. Use plain words and keep it short. If `python3` cannot start, use `python` in the same commands.

1. Run the test. It speaks one sentence, and prints the path of the settings file and any problems.

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/companion" test
   ```

2. Read the settings file if it exists, and list the voices:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/companion" voices
   ```

3. Ask the user, showing what is set now:
   - whether they heard the test. If not, first help with what the test printed, the computer's volume and the chosen speaker.
   - what to call them. Empty means no name.
   - which voice, from the list. Empty means the system's default. To let them hear one, add its name in double quotes after `test`.
   - which messages to switch off, if any.

4. Save only what they chose to change. Keep everything else in the file as it is, and create the file if it is missing. It holds one JSON object with these keys, all optional:

   | Key | Value |
   |---|---|
   | `name` | text |
   | `voice` | text |
   | `speed` | `"slow"`, `"normal"` or `"fast"` |
   | `min_turn_seconds` | number; "finished" is said only after turns this long |
   | `announce` | object with `true` or `false` for `permission`, `finished`, `error`, `push`, `ci`, `update` |
   | `enabled` | `true` or `false` |

   If the file is not valid JSON, show the user the problem and ask before you repair it.

5. Run the test again. "Settings" must say OK; if not, fix what it names. Then tell the user what is set now. Changes work at once, in every session. Mention `/voice-companion:mute` for quiet times.
