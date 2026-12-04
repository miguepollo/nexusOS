# Security

Voice can move the desktop. The boundary that matters is between the planner and the executor.

## Boundary

| Stage | May do | May not do |
| --- | --- | --- |
| `SPECULATIVE` | Read caches, call Ollama, validate JSON | Call `executor.run`, spawn a tool process, create a confirmation, write a turn row |
| `COMMITTED` | Persist the plan, create a confirmation if level 2 | Run tools |
| `EXECUTING` | Run linted level 0 and 1 tools, or level 2 after consume | Run a tool the plan did not list, run level 3, raise privileges |

`planner.py` must not import `executor` or `tools.runner`. The test in `TESTING.md` enforces that.

The model returns data. The registry returns a function. The model never returns an argv list that is executed as-is. `minecraft.launch_profile` is the one user-configured argv, and it comes from settings, not from the model. The model only supplies `profile_name`, which is checked against directory names and then substituted into the saved argv.

## Levels

| Level | Voice behavior |
| --- | --- |
| 0 | Read-only tools. Run after commit. |
| 1 | Reversible: launch a desktop app, focus or maximize a window, set a published power profile, set volume, mute, set brightness if the helper works, open an allowlisted directory, start a read-only AI task. |
| 2 | Close a window, start or stop a NEXUS Minecraft server, launch a Modrinth profile once a command exists. The entire plan waits for one human confirmation. |
| 3 | Not registered. Shell, sudo, pkexec, package install, model delete, file delete, network discovery, arbitrary hyprctl. |

A ready level-2 action blocks the level-1 actions in the same plan until the user confirms. A blocked or rejected level-2 action does not. That keeps "open Modrinth and run a profile we cannot find" able to open Modrinth.

## Privileges

- The process already refuses to start as root. Voice does not re-exec itself.
- No tool argv may be `sudo`, `pkexec`, `doas`, `su`, or `systemd-run`.
- `runner.py` rejects an argv whose first element is not in `ALLOW_BINARIES`:

```python
ALLOW_BINARIES = frozenset({
    "hyprctl",
    "wpctl",
    "pactl",
    "powerprofilesctl",
    "brightnessctl",
    "xdg-open",
    "gio",
})
```

Desktop launch binaries are not in that set. They are accepted only when they equal the cached argv for a parsed desktop file, element by element, and the first element is an absolute path or a `which` result that does not contain a slash written by the model. The model never supplies that argv.

- `shell=True` is forbidden. A unit test greps `backend/app/modules/voice` for `shell=True` and fails.
- `hyprctl` arguments are the fixed Lua strings in `TOOL_REGISTRY.md`. The adapter refuses any string containing `exec_cmd`, `exec_raw`, `kill(`, `signal(`, or `exit(`.
- Window addresses must match `^0x[0-9a-fA-F]+$`.
- Paths must resolve under a configured root. `Path.resolve()` is checked with `relative_to`. Symlinks that escape fail.

## Actor

HTTP writes from the browser keep `X-Nexus-Actor: user`.

The voice runtime does not send `agent:voice`. That prefix is rejected by middleware and by `ConfirmationService`.

Confirmation create, approve, and consume use actor `user`, which matches the existing UI. Audit rows for voice tool execution use actor `voice` and `details` `{utterance_id, plan_id, tool}`. The confirmation id is stored on the audit row when one was consumed.

Voice does not call `ConfirmationService.approve`. The user approves from the existing dialog or the Voice page button, which calls the existing approve route.

## Timeouts, cancel, and logs

Every tool has a timeout in the registry. `subprocess.run` uses that timeout. `Popen` for app launch does not wait for exit; the 2 second timeout covers only the spawn.

Emergency stop increments `generation`. The executor checks it between actions. It does not kill unrelated desktop processes. It does stop TTS playback.

Audit and `voice_turns` store tool ids, arguments, and transcripts. They do not store PCM. Arguments that look like a token (`authorization`, `password`, `key`) are not a voice tool field. `files.search` stores the query, which is a file-name fragment, not file contents.

Logs at INFO contain state names and tool ids. Transcripts are DEBUG only.

## Speculative Ollama text

Speculative transcripts are sent to local Ollama. That is still the local machine. They are not written to `ai_tasks`, so they do not appear in the AI history. They are dropped when invalidated.

## What voice will not automate

- Installing `espeak-ng`, PortAudio, or Ollama models.
- Pulling models from the enable button. The enable button only starts the runtime.
- Changing PipeWire defaults.
- Writing a Hyprland config.
- Reading `~/.local/share/ModrinthApp/app.db`.
- Typing into a terminal or into the Minecraft server console.

## Threats the design accepts

The user who can click the UI can already start servers and change settings. Voice adds a microphone. Push-to-talk is the default so the microphone is not always open. Wake mode is opt-in and still requires `voice.enabled`.

A false STT result can launch the wrong allowlisted app. Level-1 tools are reversible for that reason. Level-2 tools need a click. There is no tool whose damage cannot be described as "a window closed" or "a server start that already required confirmation".

A malicious desktop file in `~/.local/share/applications` could point `Exec` at a program. That file is the user's. The cache records the argv. Voice will launch it only when the model names that desktop id and the plan is committed. This is the same trust as the user launching the desktop file. Do not execute `Exec` lines that contain shell operators after `shlex.split` (`&&`, `;`, `|`, `` ` ``, `$`). If `shlex.split` yields a token that contains those characters, drop the desktop entry from the cache.
