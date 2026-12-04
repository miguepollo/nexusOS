# Dependencies

Runtime installs are pinned in `backend/requirements.txt` and `frontend/package.json`. The full Python tree is in `backend/requirements.lock.txt`. The frontend lockfile is `frontend/package-lock.json`.

## Runtime

| Package | Purpose | Why it is here | Optional |
| --- | --- | --- | --- |
| fastapi 0.162.0 | HTTP API, validation, OpenAPI | The planned Python API layer | No |
| uvicorn 0.54.0 | ASGI server | Serves the API without an extra process manager | No |
| websockets 17.4 | WebSocket protocol | Starlette needs it for live metrics, alerts, and the game console | No |
| react 19.3.1 | Interface | The planned UI runtime | No |
| react-dom 19.3.1 | DOM renderer | Required by React | No |

FastAPI also installs pydantic, starlette, and `opentelemetry-api`. The OpenTelemetry package is unused. The SDK and exporter are not installed.

## Development

| Package | Purpose | Why it is here | Optional |
| --- | --- | --- | --- |
| pytest 9.2.0 | Backend tests | API and unit coverage | Dev only |
| httpx 0.28.1 | Test client transport | Required by Starlette's TestClient | Dev only |
| vite 8.3.5 | Frontend dev server and build | The planned frontend toolchain | Dev only |
| typescript 7.0.2 | Type check | Catches interface mistakes without a test library | Dev only |
| @vitejs/plugin-react 6.2.1 | JSX transform | Required by the Vite React plugin | Dev only |
| @types/react, @types/react-dom | Type definitions | Required by TypeScript | Dev only |

## Considered and not added

| Option | Reason |
| --- | --- |
| SQLAlchemy | SQLite queries are few and local |
| psutil | `/proc` and `/sys` cover the first-version metrics |
| python-dotenv | A small `.env` reader is enough |
| httpx at runtime | `urllib` reaches NVD and Ollama |
| Tailwind, a component kit, an icon pack | One CSS file and inline SVGs |
| React Router, Redux, a chart library | History API, React state, and a small SVG sparkline |
| Redis, Celery, PostgreSQL, Elasticsearch, Docker as a requirement | Not needed for one local user |
| Playwright | Setup would outweigh the current UI. Browser checks were done manually and are described in `DEVELOPMENT_LOG.md` |
