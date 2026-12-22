# Voice Companion for Claude Code

Working in another tab while Claude Code runs? This plugin tells you aloud when it needs you:

- "Sam, permission needed in my-app."
- "Sam, Claude has a question in my-app."
- "Sam, Claude finished in my-app."
- "Sam, Claude stopped with an error in my-app."
- "Sam, code pushed from my-app."
- "Sam, CI passed in my-app." or "Sam, CI failed in my-app."

It uses the voice built into macOS or Windows. There is no app window, account, paid service or extra Python package. This is an independent project, not made by Anthropic.

## Status

Early version. The automated tests create real speech on Windows and macOS. The sound has been heard on Windows 11 only. Not checked yet: the sound on a real Mac, and permission alerts in the VS Code extension.

## Install

Download or clone this repository first. You need Claude Code and Python 3.9 or newer. For CI results you also need the [GitHub CLI](https://cli.github.com), signed in with `gh auth login`.

### Windows 10 and 11

1. Install [Git for Windows](https://git-scm.com/download/win), which Claude Code uses to run the plugin's hooks.
2. Check that `python --version` prints 3.9 or newer.
3. In a terminal, open this folder and check the sound:

   ```powershell
   python companion test
   ```

4. Start Claude Code with the plugin, using the path of this folder:

   ```powershell
   claude --plugin-dir "C:\path\to\claude-voice-companion"
   ```

### macOS

1. Check that `python3 --version` prints 3.9 or newer.
2. In a terminal, open this folder and check the sound:

   ```sh
   python3 companion test
   ```

3. Start Claude Code with the plugin, using the path of this folder:

   ```sh
   claude --plugin-dir "/path/to/claude-voice-companion"
   ```

### Keep it on for every session

`--plugin-dir` loads the plugin for one session. To install it, including for VS Code, run these on either system and then start a new session:

```text
claude plugin marketplace add vachan18/claude-voice-companion
claude plugin install voice-companion@voice-companion
```

## Settings

Create `config.json` in `~/.claude/voice-companion/` (on Windows, `C:\Users\<you>\.claude\voice-companion\`). Include only what you want to change. Changes apply to the next message.

```json
{
  "name": "Sam",
  "speed": "fast",
  "min_turn_seconds": 60,
  "announce": { "push": false }
}
```

| Setting | Default | Meaning |
|---|---|---|
| `enabled` | `true` | `false` turns all speech off |
| `name` | empty | What to call you |
| `voice` | empty | A voice from the list below; empty means the voice chosen in the system's settings |
| `speed` | `"normal"` | `"slow"`, `"normal"` or `"fast"` |
| `min_turn_seconds` | `30` | Say "finished" only after turns this long; `0` means every turn |
| `announce` | all `true` | Switches for `permission`, `finished`, `error`, `push`, `ci` and `update` |

### Choose a voice

List the voices, then listen to one (`python3` on macOS):

```text
python companion voices
python companion test Zira
```

Put the name you like in `"voice"`. More voices can be added in the system's speech settings: on Windows under **Time & language > Speech**, on macOS under **Accessibility > Spoken Content**. Windows' "natural" voices are made for Narrator and may not appear in the list.

## Good to know

- If work that Claude started in the background is still running, the finished message says so.
- Only pushes that Claude makes are announced, not ones you make yourself in a terminal.
- CI means GitHub Actions. If nothing starts within 2 minutes, it stays silent.
- If Claude pushes with `git -C <folder> push`, that push can be missed.
- Failed commands and tests are not announced, because Claude usually fixes them itself.
- In a terminal, Claude Code reports a permission prompt after about 6 seconds without typing, so the voice comes a little later than the prompt.
- Your prompts, commands, code and Claude's replies are never spoken or logged. The project's folder name is spoken, so mind who is listening.

## No sound?

1. Run `python companion test` (`python3` on macOS). It checks Python, the settings, the voice and the GitHub CLI.
2. Read `companion.log` in the settings folder. If it has no line for the event, the hook did not run: check that `/hooks` in Claude Code lists this plugin.
3. Check that the system is not muted and that the right speaker is selected.

## Updates

When a newer version is published, the plugin tells you as a session starts: once aloud, and on screen until you update. To update, run these and start a new session:

```text
claude plugin marketplace update voice-companion
claude plugin update voice-companion@voice-companion
```

To update automatically instead, run `/plugin` in Claude Code, open **Marketplaces**, select `voice-companion` and turn on auto-update.

The check reads this repository's version number from GitHub at most once a day and sends nothing about you or your projects. To turn it off, set `"announce": { "update": false }`. Versions before 0.3.0 do not have this check.

## Remove

Run `claude plugin uninstall voice-companion@voice-companion` and delete `~/.claude/voice-companion/`.

## Development

Run the tests with `python -m unittest discover -s tests -t . -v`. They create audio files and make no sound. The design is in [docs/spec.md](docs/spec.md).

To publish a version, raise `version` in `.claude-plugin/plugin.json` in a pull request and merge it. Users are told about it within a day of their next session. A GitHub release is optional and does not affect the notice.
