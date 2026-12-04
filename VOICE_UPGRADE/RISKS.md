# Risks

| Risk | Evidence | Mitigation in the design |
| --- | --- | --- |
| `qwen3:4b` ignores JSON schema when `think` is false | DOCUMENTED Ollama bug in that combination. Server version was not checked; the server was down. | Conformance gate. Fallback `qwen2.5:3b`. |
| First partial misses 500 ms | The partial needs at least 360 ms of audio plus compute. Unmeasured. | Acceptance target is 1200 ms. Do not block the MVP on 500 ms. |
| Final plan misses 100–300 ms when the text changed | A new Ollama call is required. | That budget applies only when the speculative plan matches. Timeout 2.5 s. |
| Whisper and Ollama fight for the GPU | 8188 MiB verified. 7B quality model is tight. | Default STT is CPU. Quality model replaces the 4B model. Refuse the 7B load when free VRAM is under 1500 MiB. |
| Python 3.14 wheel drift | cp314 wheels were listed for onnxruntime and ctranslate2 at audit time. They were not installed. | Optional requirements file. App boots if import fails. |
| `espeak-ng` missing | VERIFIED not on PATH. | TTS degrades to on-screen text. |
| Bluetooth sink | VERIFIED default sink was a Bluetooth speaker during the audit. | Benchmarks use the internal speaker. UI shows the sink name. |
| Hyprland 0.57 syntax | VERIFIED `hyprctl dispatch help` rejected the old form. Lua templates are from upstream docs, not executed in this audit. | Fixed argv templates and a verify readback. If `ok` is not returned, the tool fails closed. |
| No Modrinth profile CLI | `modrinth-app --help` did not print a CLI. Profile `PvP` does not exist. Only `Fabric 1.21.11` was listed. | Launch tool stays unavailable until the user saves an argv. |
| Brightness permissions | Sysfs node is 644 root. Write was not attempted. | Permission errors become unavailable. No sudo. |
| False STT launches an app | Level-1 tools run after commit without a second click. | PTT default. Allowlist. No shell. |
| Speculative bug executes early | The whole point of the design. | Separate modules, source test, runtime state gate, tests that assert argv stays empty. |
| Ollama keeps generating after cancel | Closing the socket is the only client cancel. | Do not overlap voice calls. Wait until close returns or 200 ms. |
| Chat task and voice share one GPU | `ai.max_concurrent_tasks` is 1 or 2. | Speculative voice yields while a chat task is active. |
| Always-on microphone | Wake mode. | Default is PTT and `voice.enabled` false. |
| Desktop file `Exec` is hostile | User-writable `~/.local/share/applications`. | Drop entries whose tokens contain shell operators. |
| Reading Modrinth `app.db` leaks a session | The file exists. | Voice does not open it. |
| Ubuntu has no Hyprland | This audit ran on Omarchy. | Window tools return unavailable. App launch via desktop files still works. |

## Residual risk

The first time the real microphone, the real 4B model, and `powerprofilesctl set` run together, something in the timing will differ from this plan. The benchmark exists to record that. It is not a license to swap the architecture for a streaming agent framework.
