# Changelog

## 0.4.1

- Commands that do not push no longer start the plugin, so it uses less of your computer.
- The log says why a message stayed silent, for example because the turn was too short.
- `min_turn_seconds` must be 0 or more. Impossible values are reported by the `test` command, and the default is used.
- Leftover files of stopped CI watchers are deleted after a day.

## 0.4.0

- New: `/voice-companion:mute` silences all sessions for a while.
- New: `/voice-companion:setup` guides you through the settings.

## 0.3.2

- Work in a folder inside a Git repository is announced with the repository's name.
- No more "CI was cancelled" when a newer push replaced the older one.
- No more "CI passed" when every check was skipped, or when GitHub gave up on one.
- The `test` command no longer crashes when the GitHub CLI does not answer.

## 0.3.1

- First release.
