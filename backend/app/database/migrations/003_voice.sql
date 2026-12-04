CREATE TABLE voice_turns (
    id TEXT PRIMARY KEY,
    utterance_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    state TEXT NOT NULL,
    final_transcript TEXT NOT NULL,
    plan_json TEXT NOT NULL,
    outcome TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_voice_turns_created ON voice_turns (created_at DESC);
