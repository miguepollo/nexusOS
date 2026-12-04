CREATE TABLE hardware_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sampled_at TEXT NOT NULL,
    payload TEXT NOT NULL
);

CREATE TABLE network_devices (
    id TEXT PRIMARY KEY,
    address TEXT NOT NULL UNIQUE,
    mac TEXT,
    hostname TEXT,
    label TEXT NOT NULL DEFAULT '',
    ports TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE cve_cache (
    cache_key TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE cve_watchlist (
    cve_id TEXT PRIMARY KEY,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE ai_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    instructions TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    allowed_tools TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE ai_tasks (
    id TEXT PRIMARY KEY,
    profile_id TEXT,
    model TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL,
    response TEXT NOT NULL DEFAULT '',
    error TEXT,
    log TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_ai_tasks_created ON ai_tasks (created_at DESC);

CREATE TABLE game_servers (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    working_directory TEXT NOT NULL,
    jar_filename TEXT NOT NULL,
    java_executable TEXT NOT NULL,
    jvm_args TEXT NOT NULL DEFAULT '[]',
    server_args TEXT NOT NULL DEFAULT '["nogui"]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE game_backups (
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL,
    server_name TEXT NOT NULL,
    path TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE research_projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE research_questions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_research_questions_project ON research_questions (project_id);

CREATE TABLE research_sources (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT,
    retrieved_at TEXT,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX idx_research_sources_project ON research_sources (project_id);

CREATE TABLE media_items (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('idea', 'video')),
    title TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL,
    planned_on TEXT,
    script TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE media_metrics (
    id TEXT PRIMARY KEY,
    item_id TEXT,
    external_video_id TEXT NOT NULL,
    metric_date TEXT NOT NULL,
    views INTEGER,
    likes INTEGER,
    comments INTEGER,
    watch_minutes REAL,
    source TEXT NOT NULL,
    imported_at TEXT NOT NULL
);

CREATE UNIQUE INDEX idx_media_metrics_identity
    ON media_metrics (external_video_id, metric_date, source);
