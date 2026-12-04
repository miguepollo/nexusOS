# NEXUS OS — Development Planning

> **Project goal:** Build a lightweight, local-first Linux command center that integrates AI, defensive security, network diagnostics, hardware monitoring, Minecraft server management, research, media planning, and Linux system tools.
>
> **Primary targets:** Omarchy Linux and Ubuntu.  
> **Design direction:** Dark cyberpunk interface with restrained violet and cyan accents.  
> **Development mode:** Autonomous, incremental, test-driven, and dependency-conscious.

---

## 0. Instructions for Cursor — Read This First

Treat this document as the implementation plan and the source of truth for scope and priorities. Before coding:

1. Inspect the repository, the existing environment, and already-installed tools.
2. Check whether a suitable dependency or implementation already exists before adding anything.
3. Create or update `DEVELOPMENT_LOG.md`, `TODO.md`, and `ARCHITECTURE.md`.
4. Implement the smallest complete vertical slice first: app starts, dashboard loads, backend responds, and real system metrics appear.
5. Continue through the phases below without asking for routine approvals. Ask for confirmation only when an action would affect the host system, user data, credentials, external accounts, or network targets beyond the explicitly configured local scope.

### Non-negotiable: keep NEXUS lightweight

NEXUS must be **balanced and lightweight**, not an excuse to install a huge framework stack.

- Do not install dozens of packages just because they are popular or convenient.
- Do not add a dependency unless it solves a concrete requirement that cannot be handled cleanly with the current stack or standard library.
- Before adding a package, record: what it does, why it is needed, why the current stack cannot do it, and its maintenance/security status.
- Prefer one library per problem. Do not add overlapping libraries for routing, state management, HTTP, forms, charts, logging, validation, or styling.
- Prefer Python's standard library and browser/platform APIs where they are sufficient.
- Reuse existing packages already present in the repository when they are suitable.
- Keep production and development dependencies separate.
- Avoid large UI component libraries. Build a small set of reusable components using the chosen styling approach.
- Avoid heavy animation libraries, multiple icon packs, multiple charting packages, and unnecessary abstraction frameworks.
- Do not add Redis, Kafka, Celery, Elasticsearch, Kubernetes, or a separate microservice for this local application unless a measured requirement proves one is necessary.
- Do not require Docker. Docker Compose may be offered as an optional path, but native local execution must work.
- Do not introduce PostgreSQL by default. Start with SQLite and a simple migration strategy.
- Do not install a local model or download model weights automatically. Detect Ollama and existing models; explain how to configure them.
- Do not install system packages, GPU drivers, kernel modules, services, or privileged components automatically.
- Do not run broad system upgrades as part of setup.
- Keep the frontend bundle, backend startup time, background polling, memory usage, and disk footprint modest.
- Prefer polling at sensible intervals and WebSockets only where live updates materially help.
- Make expensive integrations lazy or optional. A missing provider must not prevent the rest of NEXUS from starting.

**Dependency decision rule:** if the feature can be implemented reliably with the existing stack in a reasonable amount of code, do that. If a new dependency is genuinely justified, add only that dependency and document the reason in `DEPENDENCIES.md`.

### Dependency budget and review

These are guidelines, not arbitrary package-count targets:

- Frontend: keep the runtime dependency set small; avoid adding more than one package for the same concern.
- Backend: prefer FastAPI's existing ecosystem and the Python standard library; do not add a new framework inside a module.
- Add development/test packages only when they provide meaningful coverage or developer value.
- Review the dependency tree at the end of every phase. Remove unused packages and duplicate functionality.
- Pin compatible versions using the project's chosen lockfile/package manager. Do not blindly install the newest release.

Create `DEPENDENCIES.md` with a table containing package, purpose, runtime/dev classification, reason for inclusion, and whether it is optional.

---

## 1. Product Scope

NEXUS consists of one local application with eight integrated modules:

1. **AI** — Ollama discovery, models, agent/task orchestration, logs, and controlled tools.
2. **Security** — CVE intelligence, watchlists, severity filtering, and defensive inventory.
3. **Network** — local interface information, authorized LAN discovery, connectivity and diagnostics.
4. **Hardware** — CPU, memory, GPU, storage, battery, temperature, and network metrics where supported.
5. **Game** — Minecraft Java server profiles, lifecycle controls, console, backups, and available metrics.
6. **Research** — research projects, source tracking, analysis, and Markdown/PDF export.
7. **Media** — idea backlog, script editor, content workflow, calendar, and manually imported/authorized analytics.
8. **System** — Linux information, processes, user services, read-only system status, logs, and safe diagnostics.

All modules use a shared core for configuration, persistence, events, notifications, permissions, audit records, and UI navigation.

### Scope discipline

Build a useful first version, not an enterprise platform. Keep the code modular without creating unnecessary services, layers, abstractions, or distributed infrastructure. Prefer a modular monolith.

---

## 2. Recommended Lightweight Architecture

### Frontend

- React + TypeScript + Vite.
- One styling system (prefer Tailwind if already selected; otherwise use a small CSS setup rather than adding another framework).
- One small state-management solution only if React state/context becomes insufficient; do not add multiple state libraries.
- Use native `fetch` for API requests unless a demonstrated need justifies an HTTP client package.
- Use native WebSocket APIs for live updates.
- Use a single chart library only if required for the dashboard; otherwise begin with simple CSS/SVG charts.
- Use one icon set only.
- Lazy-load module pages and optional heavy views.

### Backend

- Python 3.12+ and FastAPI.
- Pydantic for request/response validation (already part of the FastAPI ecosystem).
- SQLite for local persistence.
- Use SQLAlchemy only if the project genuinely benefits from ORM features; otherwise use a simpler SQLite access layer. Do not add an ORM and a second database abstraction together.
- Use Python standard-library facilities for subprocess control, paths, logging, scheduling, and networking where practical.
- Use async tasks carefully; do not introduce a task queue service for local workloads.

### Communication

- REST for normal operations.
- WebSockets for live metrics, agent activity, console output, and notifications when needed.
- Keep event payloads typed and versionable.
- Do not create a separate message broker.

### Storage

- SQLite database in the application's user data directory.
- Store configuration separately from generated data.
- Store logs with rotation and size limits.
- Store user-selected project/server paths as configuration; never assume destructive ownership of those paths.
- Keep export files in a user-configurable location.

### Local execution

- Provide a simple development start command and a simple production/local start command.
- A single setup script may create a virtual environment and install declared project dependencies, but it must not install OS packages or change host configuration without explicit approval.
- Docker is optional, never required.

---

## 3. Suggested Repository Structure

```text
nexus-os/
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   ├── components/
│   │   │   ├── layout/
│   │   │   └── ui/
│   │   ├── modules/
│   │   │   ├── ai/
│   │   │   ├── security/
│   │   │   ├── network/
│   │   │   ├── hardware/
│   │   │   ├── game/
│   │   │   ├── research/
│   │   │   ├── media/
│   │   │   └── system/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── stores/
│   │   ├── types/
│   │   └── styles/
│   └── tests/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── core/
│   │   ├── modules/
│   │   │   ├── ai/
│   │   │   ├── security/
│   │   │   ├── network/
│   │   │   ├── hardware/
│   │   │   ├── game/
│   │   │   ├── research/
│   │   │   ├── media/
│   │   │   └── system/
│   │   ├── services/
│   │   ├── database/
│   │   └── main.py
│   └── tests/
├── docs/
├── scripts/
├── data/                 # Runtime data; do not commit user data
├── logs/                 # Runtime logs; rotate and limit size
├── .env.example
├── DEVELOPMENT_LOG.md
├── TODO.md
├── ARCHITECTURE.md
├── DEPENDENCIES.md
└── README.md
```

Adjust this structure if the existing repository already has a sound layout. Do not create empty directories or placeholder modules just to match the tree.

---

## 4. Shared Core Requirements

### Module registry

Each module should expose a small manifest or registration function with:

- Stable module ID and display name.
- Version.
- Enabled/disabled status.
- Required configuration.
- Required permissions.
- Health/status check.
- API router and UI entry point, where applicable.

Avoid building a complex third-party plugin marketplace. The initial plugin system is an internal module registry.

### Event system

Implement a lightweight in-process event dispatcher. Persist only events needed for history/auditing; do not store every high-frequency metric forever.

Example event names:

```text
hardware.metric.updated
hardware.temperature.warning
security.cve.detected
network.device.discovered
ai.task.started
ai.task.completed
ai.task.failed
game.server.started
game.server.stopped
research.report.generated
system.service.failed
```

Use bounded queues/buffers and handle slow WebSocket clients safely.

### Notifications

- INFO, WARNING, CRITICAL.
- Read/unread state.
- Timestamp and source module.
- Link to the relevant module/entity.
- Retention limit or cleanup policy.

### Permissions and confirmations

- Default to read-only.
- Centralize permissions on the backend; frontend checks are for UX, not security.
- Require explicit user confirmation for sensitive operations.
- Never allow an AI agent to confirm its own sensitive action.
- Do not create a general-purpose arbitrary shell endpoint.
- Restrict subprocesses to specific operations, validated arguments, timeouts, and least privilege.

### Audit records

Record actor/source, action, target, timestamp, outcome, and confirmation reference for sensitive actions. Never log secrets or full credential values.

---

## 5. Module Implementation Plans

### 5.1 NEXUS AI

**First release:**
- Detect whether Ollama is reachable.
- List locally installed models.
- Show provider status and useful error messages.
- Submit a chat/task request to a selected model.
- Store task history and execution states.
- Provide basic agent profiles (name, role/instructions, model, allowed tools).
- Display logs and cancellation state where cancellation is genuinely supported.

**Later enhancements:**
- Multi-agent pipelines.
- Tool handoffs.
- Agent comparison and scheduling.
- Optional OpenAI-compatible provider adapter.

Do not run several large local models concurrently by default. Add a configurable concurrency limit and conservative resource use.

### 5.2 NEXUS SECURITY

**First release:**
- Search and display CVEs using a public provider such as NVD.
- Clearly show provider, publication/update dates, severity, score, and source links.
- Search by CVE ID, product/vendor text, and severity.
- Save a local watchlist.
- Cache responses with a sensible expiration to avoid excessive requests.

**Later enhancements:**
- Optional OSV integration.
- Local package inventory matching, only with clear limitations.
- Alert rules.

Do not build exploit tooling. Respect provider rate limits and handle missing API keys gracefully.

### 5.3 NEXUS NETWORK

**First release:**
- List local interfaces, addresses, routes, and gateway where available.
- Show connectivity and latency to configured targets.
- Support explicitly configured private/local address ranges only.
- Provide a small, rate-limited TCP diagnostic for authorized local devices.
- Record discovered devices with timestamps and user-editable labels.

**Later enhancements:**
- Optional vendor lookup using a local OUI data file.
- Topology view.
- Change alerts.

No public-IP scanning, exploitation, stealth, credential attacks, or disruptive scans.

### 5.4 NEXUS HARDWARE

**First release:**
- CPU and memory usage.
- Filesystem capacity.
- Network byte counters.
- Battery status where present.
- GPU metrics through `nvidia-smi` if installed.
- Temperature data through existing Linux sensor interfaces/tools if available.
- Explicit unavailable/unsupported states.

Use a modest sampling interval (for example, 2–5 seconds for dashboard summaries). Avoid excessive polling and unbounded metric storage. Keep only a configurable history window or downsample old data.

Do not install GPU drivers, kernel modules, sensor daemons, or vendor utilities automatically.

### 5.5 NEXUS GAME

**First release:**
- User-configured Minecraft Java server profiles.
- Validate configured paths and Java executable.
- Start and stop processes owned by NEXUS.
- Stream server output to the UI.
- Send console commands only to the selected configured server.
- Show process memory and uptime.
- Create backups only after a clear user action or configured safe policy.

**Later enhancements:**
- Parse supported server logs for player count and TPS where reliable.
- Mod/plugin inventory.
- Version and configuration helpers.

Never delete worlds or backups automatically. Never run server processes as root. Do not assume a server directory belongs to NEXUS.

### 5.6 NEXUS RESEARCH

**First release:**
- Create research projects and questions.
- Add sources manually or through an optional search adapter.
- Store source title, URL, retrieval time, and notes.
- Generate a Markdown report from collected material.
- Keep citations connected to source records.

**Later enhancements:**
- Configurable search provider.
- Local document ingestion.
- PDF export if a lightweight, maintainable PDF solution is justified.
- AI-assisted source comparison.

No fabricated citations or unsupported factual claims. Do not make web access a requirement for app startup.

### 5.7 NEXUS MEDIA

**First release:**
- Store ideas, videos, scripts, tags, and production status.
- Support a simple editorial calendar.
- Import metrics manually using a documented CSV format.
- Compare stored metrics without inventing missing values.

**Later enhancements:**
- Optional YouTube Data API integration.
- OAuth only when explicitly configured and authorized.

Do not store account passwords or scrape private account pages.

### 5.8 NEXUS SYSTEM

**First release:**
- Display distro, kernel, uptime, CPU, memory, disks, and process summary.
- List the current user's systemd services where available.
- Show system service status in read-only mode when permissions allow.
- Read only logs accessible to the current user.
- Provide safe diagnostics and copyable commands.

**Later enhancements:**
- Allowlisted user-service start/stop/restart with confirmation.
- Optional terminal panel only if it can be safely isolated and permissioned.

Never run the web backend as root. Never provide unrestricted shell access through an HTTP endpoint.

---

## 6. UI / UX Plan

Build a polished desktop-first interface with:

- Collapsible left navigation.
- Compact top status bar.
- Overview dashboard.
- Module-specific pages.
- Activity and notification center.
- Search and `Ctrl+K` command palette.
- Reusable cards, tables, badges, dialogs, forms, charts, and empty/error states.

### Visual language

- Graphite / blue-black backgrounds.
- Violet and cyan as accent colors, used sparingly.
- Subtle borders and restrained glow.
- Consistent spacing and typography.
- Minimal animation; respect reduced-motion preferences.
- Clear contrast and keyboard accessibility.

Do not add multiple UI libraries. Keep components small and reusable. Avoid large animation effects and decorative widgets that have no functional purpose.

---

## 7. API and Realtime Plan

Use a versioned API under `/api/v1`.

Initial route groups:

```text
/health
/api/v1/modules
/api/v1/system
/api/v1/hardware/metrics
/api/v1/network/interfaces
/api/v1/network/devices
/api/v1/security/cves
/api/v1/ai/providers
/api/v1/ai/models
/api/v1/ai/tasks
/api/v1/game/servers
/api/v1/research/projects
/api/v1/media/videos
/api/v1/notifications
/api/v1/events
```

Add WebSockets only for genuinely live views, such as:

```text
/ws/v1/hardware
/ws/v1/agents
/ws/v1/game/servers/{server_id}/console
/ws/v1/notifications
```

Document endpoints using FastAPI's OpenAPI support. Validate all inputs and return consistent errors. Add pagination and bounded result sizes where needed.

---

## 8. Phased Roadmap and Acceptance Gates

Work phase by phase. Keep the app runnable after each phase. Do not start all eight modules at once.

### Phase 0 — Repository and environment audit

Tasks:
- Inspect existing files, package managers, Python/Node versions, and installed tools.
- Identify existing code that should be reused.
- Record assumptions and platform limitations.
- Create `DEVELOPMENT_LOG.md`, `TODO.md`, `ARCHITECTURE.md`, and `DEPENDENCIES.md`.

**Gate:** a documented plan exists; no unnecessary packages have been installed.

### Phase 1 — Minimal runnable foundation

Tasks:
- Create frontend and backend startup paths.
- Add health endpoint.
- Add one simple dashboard page.
- Connect frontend to backend.
- Configure SQLite only when persistence is needed.
- Add basic test commands.

**Gate:** one documented command starts the app; health check succeeds; frontend displays backend status.

### Phase 2 — Visual system and navigation

Tasks:
- Implement dark theme and accent tokens.
- Sidebar, topbar, dashboard layout, reusable UI primitives.
- Module navigation and responsive behavior.
- Loading, empty, error, and disconnected states.

**Gate:** all eight modules are navigable, even if some are still marked as planned/not configured. No fake functional claims.

### Phase 3 — Core services

Tasks:
- Module registry.
- Settings/configuration.
- Event dispatcher.
- Notifications.
- Permission checks.
- Audit records.
- WebSocket foundation only where needed.

**Gate:** module registration, event delivery, notification persistence, and permission tests pass.

### Phase 4 — Hardware and System

Tasks:
- CPU, memory, disk, network, battery, GPU and sensors where available.
- Process and user-service visibility.
- Graceful handling for missing commands/sensors.

**Gate:** dashboard uses real host data; unsupported metrics are identified honestly; polling is bounded.

### Phase 5 — Security and Network

Tasks:
- CVE search/provider adapter and local watchlist.
- Local interface discovery and connectivity checks.
- Scoped LAN diagnostics.
- Rate limits and provider caching.

**Gate:** provider failures do not break the application; network actions reject out-of-scope targets.

### Phase 6 — AI

Tasks:
- Ollama connectivity and model discovery.
- Chat/task execution.
- Agent profiles and allowed tool registry.
- Task state/history and logs.
- Concurrency limits.

**Gate:** app remains usable when Ollama is absent; agent tools cannot execute unrestricted commands.

### Phase 7 — Minecraft

Tasks:
- Server profile CRUD.
- Safe path validation.
- Process lifecycle and console streaming.
- Resource/uptime metrics.
- Explicit backup operation.

**Gate:** test with a disposable server or mock process; do not touch existing worlds without explicit configuration and confirmation.

### Phase 8 — Research and Media

Tasks:
- Research project/source store and Markdown export.
- Media idea/video/script workflow and CSV metrics import.
- Optional integration adapter interfaces.

**Gate:** local features work without external credentials; source references and imported metric provenance are preserved.

### Phase 9 — Integration and polish

Tasks:
- Connect module events to notifications.
- Add useful cross-module links and search.
- Dashboard widget configuration if feasible without adding heavy dependencies.
- Performance and accessibility review.

**Gate:** no duplicate or inconsistent state systems; no unnecessary background polling.

### Phase 10 — QA and delivery

Tasks:
- Run backend and frontend test suites.
- Run lint/type checks if configured.
- Test clean setup from documented instructions.
- Review dependency tree and remove unused packages.
- Review security and data handling.
- Finish documentation and changelog.

**Gate:** deliver a reproducible local application with a truthful completion report.

---

## 9. Testing Strategy

Keep the test stack small.

- Backend: use `pytest` for unit and API tests.
- Frontend: use the project's existing test tooling; add a component test library only if needed.
- End-to-end browser testing: add Playwright only if the project can support it without making the basic setup too heavy; otherwise document manual smoke tests and add E2E later.
- External providers: mock HTTP responses in automated tests.
- Host integrations: test capability detection and unavailable states without requiring actual hardware.
- Minecraft: use a temporary test directory and mock process where a real disposable server is unavailable.

Required checks:

- Backend starts and health endpoint responds.
- Frontend builds and connects to backend.
- Database survives application restart.
- Permissions reject unauthorized operations.
- WebSocket clients can disconnect/reconnect safely.
- Missing Ollama, `nvidia-smi`, sensors, CVE provider, or Minecraft server does not crash NEXUS.
- User-configured paths are validated.
- No secrets appear in logs.

Never report a test as passed unless it was actually executed.

---

## 10. Performance and Resource Targets

Treat NEXUS as a desktop utility, not a large enterprise web stack.

- Keep background CPU usage low while idle.
- Use bounded polling and configurable intervals.
- Do not continuously poll every module when its page is inactive unless required for an alert.
- Bound WebSocket queues and in-memory histories.
- Rotate logs and cap retained history.
- Lazy-load infrequently used module pages.
- Avoid loading large datasets into the browser.
- Avoid automatically starting AI inference or Minecraft servers.
- Do not run multiple model jobs concurrently by default.
- Prefer event-driven updates over aggressive polling where practical.

Measure actual resource use where possible and record it in the development log. Do not make unsupported performance claims.

---

## 11. Definition of Done

A feature is complete only when:

- It has a real implementation, not just a visual control.
- Inputs are validated.
- Errors and unavailable integrations are handled.
- Permissions are enforced server-side.
- Tests exist and have been run, or a clear reason is documented if automated testing is not practical.
- Documentation is updated.

The project is ready for handoff when:

- The app starts locally using documented instructions.
- The dashboard and module navigation work.
- All eight module areas are represented honestly.
- Core implemented features work with real local data or configured providers.
- Data persists where expected.
- Sensitive actions require confirmation.
- Automated checks pass, with any failures listed.
- No known critical security issue remains.
- Dependency review is complete.
- No unnecessary infrastructure is required.

---

## 12. Final Handoff Report

At the end of the autonomous session, update the documentation and report:

1. What was implemented.
2. Which phases were completed.
3. Which modules are complete, partial, or not started.
4. Commands used to install, start, stop, test, and troubleshoot.
5. Tests actually executed and exact outcomes.
6. Dependencies added and why each was needed.
7. Integrations requiring user configuration.
8. Known limitations and bugs.
9. Security-sensitive actions that remain disabled or require setup.
10. The next highest-value tasks.

**Final instruction:** Build NEXUS incrementally as a lightweight, maintainable modular monolith. Prefer a small, reliable implementation over an impressive but dependency-heavy architecture. Keep it runnable throughout development, and never sacrifice user data or host-system safety for autonomy.
