# Tool registry

The model may emit only these tool ids. `tools/registry.py` is the allowlist. `tools/runner.py` is the only subprocess boundary. Every command below is an argv list. `shell` is false. If a binary is missing, the tool's cache state is `unavailable` and lint marks the action `BLOCKED`.

Levels:

| Level | Meaning |
| --- | --- |
| 0 | Read. No confirmation. |
| 1 | Reversible local action. Runs after commit with no extra dialog. |
| 2 | Needs `voice.plan.confirm` or an existing NEXUS confirmation. The whole plan waits. |
| 3 | Not in this registry. The planner cannot call it. |

Timeouts are per action, wall clock, around the subprocess or in-process call.

## Shared result

```python
class ToolResult(BaseModel):
    ok: bool
    code: str
    message: str
    payload: dict
```

`message` is a short English diagnostic for logs. The spoken sentence stays in the plan's `say` field.

## Verification method, shared

A tool is verified for the cache when its binary exists (`shutil.which`) or its in-process dependency returns without `ApiError`. Argument verification is the Pydantic model. After a level-1 mutation, the executor reads the matching getter once and records whether the observed value matches the request. A mismatch sets `ok` false and `code` `verify_failed`. It does not retry.

## Applications

Desktop files are read from:

- `/usr/share/applications`
- `/usr/local/share/applications`
- `~/.local/share/applications`

Parsed with `configparser`, not executed. `Exec` is split with `shlex.split`. Tokens `%f`, `%F`, `%u`, `%U`, `%i`, `%c`, `%k`, and `%%` are removed. If the resulting argv is empty, the app is not listed. The binary must be an absolute path or a name found with `shutil.which`. The cache id is the desktop file stem (`modrinth-app`).

VERIFIED example: `/usr/share/applications/modrinth-app.desktop` has `Exec=modrinth-app %u` and `Name=Modrinth App`. Cache entry id `modrinth-app`, argv `["modrinth-app"]`.

### `apps.list`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 1.0 s |
| Platforms | Any Linux with those directories readable |
| Input | `{}` |
| Output | `{apps: [{id, name}]}` max 200 |
| Verify | Directory scan only |

### `apps.launch`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 2.0 s |
| Platforms | Linux, desktop file present |
| Input | `{app_id: string, maxLength 80}` |
| Output | `{pid: int}` |
| Verify | `app_id` is in the cache. `subprocess.Popen(argv, start_new_session=True, stdout=DEVNULL, stderr=DEVNULL)`. Do not wait for the GUI to exit. Verify by the child pid being greater than 0. Do not require the window to map; Hyprland focus is a different tool. |

### `apps.close`

Not provided. Closing an application by name is `windows.close` on a matched window, level 2. There is no `pkill`.

## Windows

### Hyprland 0.57 adapter

VERIFIED: `hyprctl` exists, version 0.57.1, and `hyprctl clients -j` returns the keys listed in the audit. `hyprctl dispatch help` does not accept the old syntax.

DOCUMENTED from the current Hyprland dispatcher page and `docs/hyprctl.1.rst`: dispatch evaluates a Lua dispatcher object. Examples upstream include `hyprctl dispatch "hl.dsp.window.close()"`.

DECISION. The adapter may run only these argv forms, after the address matches `^0x[0-9a-fA-F]+$`:

```text
["hyprctl", "clients", "-j"]
["hyprctl", "dispatch", "hl.dsp.focus({ window = '0xADDR' })"]
["hyprctl", "dispatch", "hl.dsp.window.close({ window = '0xADDR' })"]
["hyprctl", "dispatch", "hl.dsp.window.fullscreen({ window = '0xADDR', mode = 'maximized', action = 'set' })"]
["hyprctl", "dispatch", "hl.dsp.window.fullscreen({ window = '0xADDR', mode = 'maximized', action = 'unset' })"]
```

The address is interpolated only after the regex matches. It is never passed through a shell.

Forbidden even though Hyprland documents them: `hl.dsp.exec_cmd`, `hl.dsp.exec_raw`, `hl.dsp.window.kill`, `hl.dsp.window.signal`, `hl.dsp.exit`. `exec_cmd` runs `sh -c`. Voice must not call it.

`windows.minimize` has no dispatcher in the Hyprland 0.57 table that was reviewed. The tool exists so the model can ask, and the Hyprland adapter returns `unavailable` with reason `Hyprland has no minimize dispatcher.` Do not emulate minimize by moving the window to a special workspace.

Ubuntu or GNOME: `hyprctl` is absent. All window tools return `unavailable` with reason `No supported window adapter.` Do not add `wmctrl` or a GNOME eval script in this version. `wmctrl` was not installed here.

### `windows.list`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 1.0 s |
| Input | `{}` |
| Output | `{windows: [{address, title, class, fullscreen}]}` |
| Verify | JSON parse of `hyprctl clients -j`. Drop windows with `mapped` false. Titles are truncated to 120 characters. |

### `windows.focus`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.0 s |
| Input | `{address: string}` |
| Output | `{address}` |
| Verify | stdout strip equals `ok`. Then list again and check the focused window if the JSON exposes focus. If focus cannot be read back, accept `ok` from hyprctl and set `code` to `dispatched`. |

The model does not receive raw addresses in the speculative prompt unless `windows.list` was a previous level-0 action in the same committed plan. For speculative lint, `address` must match the regex and must be present in the cache filled by the last `windows.list` probe. The cache probe for windows runs at commit time for focus, close, and fullscreen, not on every partial, because window titles are personal. Speculative lint of a window action without a cached address is `BLOCKED`, not a guess.

### `windows.maximize`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.0 s |
| Input | `{address: string, enabled: bool}` |
| Output | `{address, enabled}` |
| Verify | hyprctl returns `ok`. `enabled true` uses `action = 'set'`. `enabled false` uses `action = 'unset'`. |

### `windows.minimize`

| Field | Value |
| --- | --- |
| Level | 1 on adapters that support it. None do today. |
| Timeout | 1.0 s |
| Input | `{address: string}` |
| Output | unavailable |
| Verify | Adapter returns unavailable. Action lint is `BLOCKED`. |

### `windows.close`

| Field | Value |
| --- | --- |
| Level | 2 |
| Timeout | 1.0 s |
| Input | `{address: string}` |
| Output | `{address}` |
| Verify | hyprctl returns `ok`. This uses graceful `window.close`, not `kill`. The plan waits for confirmation because unsaved work can be lost. |

## Power

VERIFIED command: `powerprofilesctl list` on this machine printed `performance` (active), `balanced`, and `power-saver`.

### `power.get`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 1.0 s |
| Input | `{}` |
| Output | `{active: string, profiles: [string]}` |
| Verify | Parse lines that match `^[* ] ([a-z-]+):`. The starred line is active. |

### `power.set_profile`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 2.0 s |
| Input | `{profile_id: string}` |
| Output | `{profile_id}` |
| Verify | `profile_id` must be one of the ids from the last successful `power.get` cache. Argv: `["powerprofilesctl", "set", profile_id]`. Then run `power.get` and require `active == profile_id`. |

The Spanish word "rendimiento" maps in the planner prompt examples to `performance`, "equilibrado" to `balanced`, and "ahorro" to `power-saver`. The model still has to emit the id. The runner does not do fuzzy matching.

## Audio

VERIFIED: `wpctl get-volume @DEFAULT_AUDIO_SINK@` returned a volume line on this machine.

### `audio.get`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 1.0 s |
| Input | `{}` |
| Output | `{volume: float, muted: bool, sink: string}` |
| Verify | `["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"]`. Parse `Volume: <float>` and treat the output as muted when it contains `[MUTED]`. |

### `audio.set_volume`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.0 s |
| Input | `{percent: int}` 0–100 |
| Output | `{percent}` |
| Verify | Convert percent to a string with two decimals (`0.40` for 40). Argv: `["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", value]`. Read back with `audio.get`. Accept a difference of 0.02. |

### `audio.mute`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.0 s |
| Input | `{muted: bool}` |
| Output | `{muted}` |
| Verify | `["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" or "0"]`. Read back. |

Do not use `pactl` when `wpctl` exists. If `wpctl` is missing and `pactl` exists, the adapter may use `["pactl", "get-sink-volume", "@DEFAULT_SINK@"]` and `["pactl", "set-sink-volume", "@DEFAULT_SINK@", "40%"]` and `["pactl", "set-sink-mute", "@DEFAULT_SINK@", "1"]`. That `pactl` form was not executed in the audit. Implement it only as the fallback branch and mark the cache `degraded` until a get-volume parse succeeds.

## Display

### `display.get_brightness`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 1.0 s |
| Input | `{}` |
| Output | `{percent: int, device: string}` |
| Verify | `["brightnessctl", "-d", "amdgpu_bl2", "-m"]` when that device exists, else `["brightnessctl", "-m"]`. Parse the machine-readable line. VERIFIED: `brightnessctl --list` showed `amdgpu_bl2`. |

### `display.set_brightness`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.5 s |
| Input | `{percent: int}` 5–100 |
| Output | `{percent}` or unavailable |
| Verify | Percent below 5 is rejected so the screen cannot be turned fully off by voice. Argv: `["brightnessctl", "-d", device, "set", f"{percent}%"]`. If the exit status is non-zero, return `unavailable`. Do not retry with sudo. |

ASSUMPTION: on this laptop the sysfs node is not writable by the user. The tool is still implemented. Expect `BLOCKED` or a failed verify until the user has a working brightness helper. The planner digest includes `brightness_write: false` when a probe set is not possible. The probe is not a write. Probe is: sysfs mode is not writable by the current uid and `brightnessctl` is present. Digest says write is unverified rather than false, until one real set has succeeded in this process. Speculative plans may include the action; commit re-checks. If the first real set fails with a permission error, cache `brightness_write` as false for 10 minutes.

## Hardware

These call `HardwareService.sample()` in-process. They do not shell out except for the `nvidia-smi` call already inside the hardware service.

| Tool | Level | Timeout | Input | Output |
| --- | --- | --- | --- | --- |
| `hardware.summary` | 0 | 2.0 s | `{}` | The sample dict, unchanged |
| `hardware.cpu` | 0 | 2.0 s | `{}` | `sample["cpu"]` |
| `hardware.memory` | 0 | 2.0 s | `{}` | `sample["memory"]` |
| `hardware.gpu` | 0 | 2.0 s | `{}` | `sample["gpu"]` |
| `hardware.disks` | 0 | 2.0 s | `{}` | `{disks: sample["disks"]}` |
| `hardware.temperatures` | 0 | 2.0 s | `{}` | `{temperatures: sample["temperatures"]}` |

Spoken answers use `used_bytes`, `available_bytes`, and `total_bytes` for memory. "Cuánto me queda libre" reads `available_bytes`. If `gpu.available` is false, the `say` text uses `gpu.reason` and does not invent a utilization number.

## Files

### `files.open_directory`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 2.0 s |
| Input | `{directory_id: string}` |
| Output | `{path}` |
| Verify | `directory_id` is a key of `voice.allowed_directories` stored as objects `{id, path}` — see the note below. Path is resolved. The resolved path must be the configured path or a child of it. Symlinks that escape are rejected. Argv: `["xdg-open", resolved]`. |

Settings shape for this tool, replacing the bare string list if both cannot be expressed: store `voice.allowed_directories` as a list of `{id, path}` with at most 16 items. `id` matches `^[a-z0-9-]{1,32}$`. Default is `[]`, so the tool is `BLOCKED` until the user adds a directory in Settings. There is no default of `$HOME`.

### `files.search`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 2.0 s |
| Input | `{directory_id: string, query: string}` |
| Output | `{matches: [string]}` max 20 |
| Verify | Same path rules. `query` is 1–40 characters, no slash, no null. Match file names with `casefold` containment. Walk with `Path.rglob` but stop at depth 4 and at 2000 visited files. Do not follow symlinks (`follow_symlinks` false on the walk). Do not run `find` or `grep`. |

## Minecraft and Modrinth

Two different things exist on this machine:

- NEXUS `GameManager` profiles are Java dedicated servers in SQLite. Tools prefix `game.`.
- Modrinth App profiles are directories under `~/.local/share/ModrinthApp/profiles`. VERIFIED name: `Fabric 1.21.11`. There was no `PvP` directory. `app.db` is not read.

### `minecraft.launchers`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{}` |
| Output | `{modrinth_app: bool, profiles_dir: string or null}` |
| Verify | Desktop id `modrinth-app` present, and whether the profiles directory exists. |

### `minecraft.profiles`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{}` |
| Output | `{profiles: [string]}` |
| Verify | Immediate child directory names of the profiles directory. Names are truncated to 80 characters. This is the only discovery method. |

### `minecraft.launch_profile`

| Field | Value |
| --- | --- |
| Level | 2 |
| Timeout | 3.0 s |
| Input | `{profile_name: string}` |
| Output | `{pid}` or unavailable |
| Verify | `profile_name` must equal a directory name. A launcher command is taken from `voice.launcher_commands["modrinth"]`, a list of strings. The token `{profile}` is replaced with the profile name. If the setting is missing, the tool is `unavailable` with reason `No Modrinth launch command is configured.` The audit found no headless CLI: `modrinth-app --help` did not return usage. Do not invent `modrinth-app profile <name>`. |

Until the user saves a command they have checked themselves, "ejecuta mi perfil PvP" lints as `BLOCKED`. The rest of a mixed plan can still run when the blocked action is not level 2 in the ready set. A blocked level-2 action does not force a confirmation dialog.

### `game.servers`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{}` |
| Output | `{servers: [{id, name, running}]}` |
| Verify | `GameManager.list_servers()` |

### `game.server_start` and `game.server_stop`

| Field | Value |
| --- | --- |
| Level | 2 |
| Timeout | 8.0 s for start, 6.0 s for stop |
| Input | `{server_id: string}` |
| Output | the existing describe dict |
| Verify | These call `GameManager.start` and `GameManager.stop`, which already require a confirmation. Use action names `game.server.start` and `game.server.stop` with the existing confirmation flow, not `voice.plan.confirm`, so the existing tests stay valid. Voice creates that confirmation as actor `user` and does not auto-approve it. The Voice page's confirm button approves it through the existing endpoint. |

Voice does not expose backup, delete, or console commands.

## NEXUS

### `nexus.agents`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{}` |
| Output | `{profiles: [{id, name, model}]}` |
| Verify | `AiService.list_profiles()` |

### `nexus.agent_launch`

| Field | Value |
| --- | --- |
| Level | 1 |
| Timeout | 1.0 s |
| Input | `{profile_id: string, prompt: string}` |
| Output | `{task_id}` |
| Verify | `prompt` length 1–2000, shorter than the chat task limit on purpose. `AiService.create_task`. This starts a read-only chat task. It does not expand `SAFE_TOOLS`. The voice executor does not wait for the task to finish. |

### `nexus.tasks`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{limit: int}` 1–10 |
| Output | `{tasks: [{id, status, model}]}` |
| Verify | `AiService.list_tasks` |

### `nexus.alerts`

| Field | Value |
| --- | --- |
| Level | 0 |
| Timeout | 0.5 s |
| Input | `{}` |
| Output | `{unread: int, items: [{title, level}]}` max 5 |
| Verify | `NotificationService` |

## Explicitly absent

These strings are rejected if the model emits them: `shell`, `terminal`, `sudo`, `pkexec`, `bash`, `sh`, `system.run`, `files.delete`, `files.write`, `network.discover`, `ai.model.delete`, `hyprctl` as a tool id, `exec`. Rejection is `REJECTED`, and the action does not run.

## Prompt catalog line

Each tool is one line in the user message, generated from the registry, not hand-copied into a second list:

```text
apps.launch level=1 args=app_id
power.set_profile level=1 args=profile_id
minecraft.launch_profile level=2 args=profile_name available=false
```

`available=false` is the cache. The model should prefer not to emit unavailable tools. Lint enforces that even if it does.
