# NEXUS OS

NEXUS is a local command center for a Linux desktop. It shows real host metrics, keeps notes and research on this machine, and talks to optional local tools such as Ollama. It does not require Docker, PostgreSQL, or a queue service.

Primary targets are Omarchy and other Linux systems with Python 3.12+ and Node.js.

## Run it

```bash
./scripts/setup.sh
./scripts/dev.sh
```

- App: http://127.0.0.1:5173
- API and OpenAPI: http://127.0.0.1:8787/docs

`./scripts/serve.sh` builds the frontend and serves the app and API together on port 8787.

`./scripts/test.sh` runs the backend tests and the frontend type check.

Stop a running session with Ctrl+C in the terminal that started it.

## What is included

| Module | First version |
| --- | --- |
| Overview | Live CPU, memory, disk, and battery, plus module health |
| Hardware | Host metrics, temperatures, battery, NVIDIA data when `nvidia-smi` works |
| System | Distro, processes, read-only systemd lists, user journal, four fixed diagnostics |
| Network | Interfaces and gateway, saved connectivity targets, private-range TCP checks |
| Security | NVD search, cache, and a local watchlist |
| AI | Ollama discovery, one-at-a-time tasks, profiles, read-only tools |
| Game | Minecraft Java profiles, start/stop, console, and explicit backups |
| Research | Projects, questions, sources, Markdown export |
| Media | Ideas, videos, calendar, CSV metrics |

## Configuration

Copy `.env.example` to `.env` if you want to override defaults. Useful variables:

- `NEXUS_HOST` and `NEXUS_PORT` (default `127.0.0.1:8787`)
- `NEXUS_ALLOW_REMOTE=1` only if you intentionally bind off loopback
- `NEXUS_AUTH_TOKEN` optional shared token
- `NEXUS_DATA_DIR` and `NEXUS_LOG_DIR`
- `NEXUS_OLLAMA_URL` (default `http://127.0.0.1:11434`)

NVD works without a key at the public rate limit. A key can be saved in Settings. It is stored locally and is not printed back.

Ollama and Java are detected. NEXUS does not install them, download models, or change system packages.

## Safety

- The API listens on loopback unless remote bind is explicitly enabled.
- NEXUS refuses to start as root and will not launch a Minecraft process as root.
- There is no general shell endpoint. Diagnostics are a fixed list of commands.
- Network discovery is limited to a private allowlist, at most 256 addresses, and a few TCP ports. Public addresses are rejected.
- Start, stop, backup, delete, and discovery ask for confirmation. An `agent:` actor cannot approve or perform writes.
- AI tools are read-only. There is no shell tool.
- Backups are created only after confirmation. Worlds and backups are not deleted automatically.

## Tests

Backend: 31 pytest tests, including persistence across restart, permission checks, provider failure, scoped network checks, a fake Java process, and CSV/Markdown behavior.

Frontend: `tsc --noEmit` and `vite build`. Browser checks covered the overview, hardware, system diagnostics, network scope rejection, AI provider status, and the other module pages.

## Layout

`backend/app` is the FastAPI application. `frontend/src` is the Vite React application. Runtime SQLite data and logs are created under `data/` and `logs/` and are not committed.
