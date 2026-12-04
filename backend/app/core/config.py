from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Config:
    host: str
    port: int
    data_dir: Path
    log_dir: Path
    log_level: str
    ollama_base_url: str
    auth_token: str
    allow_remote: bool
    frontend_dist: Path
    repo_root: Path

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv(REPO_ROOT / ".env")
        host = os.environ.get("NEXUS_HOST", "127.0.0.1").strip() or "127.0.0.1"
        allow_remote = os.environ.get("NEXUS_ALLOW_REMOTE") == "1"
        if host not in LOOPBACK_HOSTS and not allow_remote:
            raise RuntimeError(
                "Refusing to bind to a non-loopback host without NEXUS_ALLOW_REMOTE=1."
            )
        data_dir = Path(os.environ.get("NEXUS_DATA_DIR", REPO_ROOT / "data")).expanduser()
        log_dir = Path(os.environ.get("NEXUS_LOG_DIR", REPO_ROOT / "logs")).expanduser()
        return cls(
            host=host,
            port=int(os.environ.get("NEXUS_PORT", "8787")),
            data_dir=data_dir,
            log_dir=log_dir,
            log_level=os.environ.get("NEXUS_LOG_LEVEL", "INFO"),
            ollama_base_url=os.environ.get("NEXUS_OLLAMA_URL", "http://127.0.0.1:11434"),
            auth_token=os.environ.get("NEXUS_AUTH_TOKEN", ""),
            allow_remote=allow_remote,
            frontend_dist=REPO_ROOT / "frontend" / "dist",
            repo_root=REPO_ROOT,
        )
