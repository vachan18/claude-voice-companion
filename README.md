<p align="center"><img src="assets/icon.png" width="160" alt="Voice Companion icon"></p>

# Voice Companion for Claude Code

A Claude Code plugin that tells you aloud when Claude needs you.

Claude often works for minutes at a time, so you switch to something else. Then it stops to ask for permission, and you only notice much later. With this plugin you hear it:

> "Sam, permission needed in my-app."

It uses the voice already built into Windows or macOS. There is nothing to pay for, no account to create and no app window.

## What it says

| When | You hear |
|---|---|
| Claude needs your permission | "Sam, permission needed in my-app." |
| Claude asks you a question | "Sam, Claude has a question in my-app." |
| Claude finishes a turn of 30 seconds or more | "Sam, Claude finished in my-app." |
| Claude stops because of an error | "Sam, Claude stopped with an error in my-app." |
| Claude pushes code, or the push fails | "Sam, code pushed from my-app." or "Sam, git push failed in my-app." |
| GitHub Actions finishes after that push | "Sam, CI passed in my-app." or "Sam, CI failed in my-app." |

It only speaks. It does not listen, and you cannot talk to it.

## Get started

**1. Check what you need**

- Windows 10 or 11, or macOS
- [Claude Code](https://code.claude.com/docs/en/overview)
- [Python](https://www.python.org/downloads/) 3.9 or newer
- On Windows, [Git for Windows](https://git-scm.com/download/win)
- Only for CI results, the [GitHub CLI](https://cli.github.com), signed in with `gh auth login`

**2. Install the plugin.** Run these in a terminal:

```text
claude plugin marketplace add vachan18/claude-voice-companion
claude plugin install voice-companion@voice-companion
```

**3. Check the sound.** You should hear "Voice companion is ready." On macOS, type `python3` instead of `python`.

```text
python "$HOME/.claude/plugins/marketplaces/voice-companion/companion" test
```

**4. Start a new Claude Code session.** The plugin now runs by itself in every session. Sessions that were already open do not have it.

## Make it yours

In Claude Code, type `/voice-companion:setup`. It asks for your name, voice and which messages you want, saves them, and plays a test.

To do it by hand, create a file named `config.json` in the folder `.claude/voice-companion` inside your home folder:

```json
{
  "name": "Sam",
  "voice": "Zira"
}
```

Include only what you want to change. Changes apply from the next message.

| Setting | Default | Meaning |
|---|---|---|
| `name` | empty | What to call you |
| `voice` | empty | Which voice to use; empty means your system's default |
| `speed` | `"normal"` | `"slow"`, `"normal"` or `"fast"` |
| `min_turn_seconds` | `30` | Say "finished" only after turns this long; `0` means every turn |
| `announce` | all on | Switch off single messages, for example `{ "push": false, "ci": false }`. The names are `permission`, `finished`, `error`, `push`, `ci` and `update` |
| `enabled` | `true` | `false` turns all speech off |

To see the voices you have, and to listen to one:

```text
python "$HOME/.claude/plugins/marketplaces/voice-companion/companion" voices
python "$HOME/.claude/plugins/marketplaces/voice-companion/companion" test Zira
```

You can add more voices in your system's speech settings.

## Mute it for a while

In Claude Code, type one of these. It works in all sessions at once, and the sound comes back by itself.

| Type | What happens |
|---|---|
| `/voice-companion:mute` | Silent for 60 minutes |
| `/voice-companion:mute 15` | Silent for 15 minutes; up to 1440, which is a day |
| `/voice-companion:mute off` | Sound on again now |

Messages from that time are not repeated later. If GitHub Actions finishes after the mute ends, you still hear the result.

## Good to know

- **Privacy:** your prompts, code, commands and Claude's replies are never spoken or saved. The project's folder name is spoken, so mind who is listening.
- **Permission messages** can come about 6 seconds after the prompt appears. Claude Code waits to see whether you are already there.
- **Pushes** are announced only when Claude makes them, not when you push yourself. If Claude pushes a different project from the one it is working in, you hear that repository's name but no CI result.
- **CI** means GitHub Actions. If nothing starts within 2 minutes, every check is skipped, or a newer push cancels the checks, it stays silent.

## No sound?

1. Run the `test` command from step 3 above. It checks Python, whether you muted it, your settings, the voice and the GitHub CLI.
2. Check that your computer is not muted and that the right speaker is selected.
3. In Claude Code, type `/hooks` and check that the plugin is listed. If not, start a new session.
4. Look in `companion.log`, in the same folder as `config.json`. It lists what was spoken, why a message stayed silent, and what went wrong.

## Update or remove

When a new version is out, the plugin tells you at the start of a session. To update, run these and start a new session:

```text
claude plugin marketplace update voice-companion
claude plugin update voice-companion@voice-companion
```

To find out, it reads this repository's version number from GitHub at most once a day. It sends nothing about you or your projects, and you can switch it off with `"announce": { "update": false }`.

To remove the plugin, run `claude plugin uninstall voice-companion@voice-companion` and delete the `.claude/voice-companion` folder in your home folder.

## Status

This is an early version. It is used on Windows 11. On macOS the automated tests create real speech, but nobody has confirmed the sound on a real Mac yet. Permission messages in the VS Code extension are not confirmed yet either. If you try one of these, please [open an issue](https://github.com/vachan18/claude-voice-companion/issues) and say how it went.

## For developers

Run the tests from this folder. They create audio files but make no sound:

```text
python -m unittest discover -s tests -t . -v
```

To try your changes, start Claude Code with `claude --plugin-dir <path to this folder>`. [docs/spec.md](docs/spec.md) explains the design. Check the style with `pipx run ruff==0.17.6 check .`. To publish a version, raise `version` in `.claude-plugin/plugin.json` and describe it in [CHANGELOG.md](CHANGELOG.md) in a pull request, and merge it.

This is an independent project, not made by Anthropic. It is available under the [MIT license](LICENSE).
