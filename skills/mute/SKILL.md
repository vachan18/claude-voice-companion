---
name: mute
description: Silence Voice Companion for a while, or turn the sound on again
argument-hint: "[minutes | off]"
disable-model-invocation: true
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/companion" mute *), Bash(python "${CLAUDE_PLUGIN_ROOT}/companion" mute *)
---

The user wants to change Voice Companion's mute. They typed: "$ARGUMENTS"

Run one command with the Bash tool, with the number of minutes they mean, from 1 to 1440:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/companion" mute 60
```

- If they typed nothing, use `60`.
- To turn the sound on again, use `off` instead of the number.
- If `python3` cannot start, use `python` in the same command.
- If it is unclear what they mean, or it is longer than a day, change nothing and ask.

Then tell the user in one short sentence what the command printed. When it is muted, add that `/voice-companion:mute off` ends it early.
