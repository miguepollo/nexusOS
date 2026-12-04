from __future__ import annotations

import hashlib
import threading
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FILLER_SUFFIXES = frozenset({"por favor", "gracias", "vale", "ahora", "porfa"})
WAKE_WORDS = frozenset({"nexus", "nexos"})
FILLERS = frozenset({"eh", "em", "um", "mmm"})
PLAN_ACTION_LIMIT = 4


class ActionLint(str, Enum):
    READY = "ready"
    BLOCKED = "blocked"
    REJECTED = "rejected"


class PlanState(str, Enum):
    SPECULATIVE = "SPECULATIVE"
    INVALIDATED = "INVALIDATED"
    COMMITTED = "COMMITTED"
    AWAITING_CONFIRMATION = "AWAITING_CONFIRMATION"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


TERMINAL_PLAN_STATES = frozenset(
    {PlanState.COMPLETED, PlanState.FAILED, PlanState.CANCELLED}
)


class SessionState(str, Enum):
    OFF = "OFF"
    ARMED = "ARMED"
    CAPTURING = "CAPTURING"
    FINALIZING = "FINALIZING"
    SPEAKING = "SPEAKING"
    CONVERSATION = "CONVERSATION"
    STOPPED = "STOPPED"


def normalize(text: str) -> str:
    """Normalize a Spanish transcript for comparisons, not for display."""
    text = (
        text.casefold()
        .replace("á", "a")
        .replace("é", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ú", "u")
        .replace("ü", "u")
    )
    text = "".join(ch if ch.isalnum() or ch.isspace() else " " for ch in text)
    words = [word for word in text.split() if word not in FILLERS]
    if words and words[0] in WAKE_WORDS:
        words = words[1:]
    return " ".join(words)


def transcript_hash(text: str) -> str:
    return hashlib.sha256(normalize(text).encode("utf-8")).hexdigest()


def same_request(speculative_text: str, final_norm: str) -> bool:
    left = normalize(speculative_text)
    if left == final_norm:
        return True
    if final_norm.startswith(left):
        extra = final_norm[len(left) :].strip()
        return extra in FILLER_SUFFIXES
    return False


class ModelAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str = Field(min_length=1, max_length=64)
    arguments: dict = Field(default_factory=dict)


class ModelOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    say: str = Field(max_length=280)
    clarification: str | None = Field(default=None, max_length=200)
    actions: list[ModelAction] = Field(default_factory=list, max_length=PLAN_ACTION_LIMIT)


MODEL_SCHEMA: dict = {
    "type": "object",
    "additionalProperties": False,
    "required": ["say", "actions", "clarification"],
    "properties": {
        "say": {"type": "string", "maxLength": 280},
        "clarification": {"type": ["string", "null"], "maxLength": 200},
        "actions": {
            "type": "array",
            "maxItems": PLAN_ACTION_LIMIT,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["tool", "arguments"],
                "properties": {
                    "tool": {"type": "string", "maxLength": 64},
                    "arguments": {"type": "object"},
                },
            },
        },
    },
}


class ToolResult(BaseModel):
    ok: bool
    code: str
    message: str
    payload: dict = Field(default_factory=dict)


class PlanAction(BaseModel):
    action_id: str
    tool: str
    arguments: dict = Field(default_factory=dict)
    lint: ActionLint = ActionLint.REJECTED
    reason: str = ""
    level: int = 3
    timeout_s: float = 1.0


class VoicePlan(BaseModel):
    plan_id: str
    revision: int = 1
    utterance_id: str
    generation: int
    state: PlanState = PlanState.SPECULATIVE
    mode: Literal["SPECULATIVE", "FINAL"] = "SPECULATIVE"
    snapshot_id: int = 1
    transcript: str = ""
    transcript_hash: str = ""
    say: str = ""
    clarification: str | None = None
    actions: list[PlanAction] = Field(default_factory=list)
    confirmations: list[dict] = Field(default_factory=list)
    deferred: str | None = None
    results: list[dict] = Field(default_factory=list)
    error: str | None = None

    def public_dict(self) -> dict:
        return {
            "plan_id": self.plan_id,
            "revision": self.revision,
            "utterance_id": self.utterance_id,
            "generation": self.generation,
            "state": self.state.value,
            "mode": self.mode,
            "snapshot_id": self.snapshot_id,
            "transcript": self.transcript,
            "transcript_hash": self.transcript_hash,
            "say": self.say,
            "clarification": self.clarification,
            "actions": [
                {
                    "action_id": action.action_id,
                    "tool": action.tool,
                    "arguments": action.arguments,
                    "lint": action.lint.value,
                    "reason": action.reason,
                    "level": action.level,
                }
                for action in self.actions
            ],
            "confirmations": list(self.confirmations),
            "deferred": self.deferred,
            "results": list(self.results),
            "error": self.error,
        }


class PlanStore:
    """Memory-only store for the open utterance. SQLite history lives in the service."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: VoicePlan | None = None
        self._by_id: dict[str, VoicePlan] = {}

    def replace(self, plan: VoicePlan) -> VoicePlan:
        with self._lock:
            self._latest = plan
            self._by_id[plan.plan_id] = plan
            return plan

    def latest(self) -> VoicePlan | None:
        with self._lock:
            return self._latest

    def get(self, plan_id: str) -> VoicePlan | None:
        with self._lock:
            return self._by_id.get(plan_id)

    def invalidate(self, reason: str = "superseded") -> VoicePlan | None:
        with self._lock:
            plan = self._latest
            if plan is None:
                return None
            if plan.state not in TERMINAL_PLAN_STATES:
                plan.state = PlanState.INVALIDATED
                plan.error = reason
            return plan

    def clear(self) -> None:
        with self._lock:
            self._latest = None
