from __future__ import annotations

import time
from dataclasses import dataclass

from app.modules.voice.contracts import normalize

PARTIAL_HISTORY = 8
STABILITY_MS = 500
STABLE_MIN_CHARS = 8


@dataclass(frozen=True)
class Snapshot:
    text: str
    normalized: str
    snapshot_id: int
    stable: bool
    at: float


class SnapshotBuffer:
    """Keep the last partials for one utterance and decide which one is stable."""

    def __init__(
        self,
        *,
        history: int = PARTIAL_HISTORY,
        stability_ms: int = STABILITY_MS,
        min_chars: int = STABLE_MIN_CHARS,
    ) -> None:
        self.history = history
        self.stability_s = stability_ms / 1000.0
        self.min_chars = min_chars
        self._partials: list[Snapshot] = []
        self._snapshot_id = 0
        self._last_normalized = ""
        self._last_change_at = 0.0

    @property
    def partials(self) -> list[Snapshot]:
        return list(self._partials)

    @property
    def last(self) -> Snapshot | None:
        return self._partials[-1] if self._partials else None

    def reset(self) -> None:
        self._partials.clear()
        self._snapshot_id = 0
        self._last_normalized = ""
        self._last_change_at = 0.0

    def add(self, text: str, now: float | None = None) -> Snapshot:
        moment = time.monotonic() if now is None else now
        normalized = normalize(text)
        if normalized != self._last_normalized:
            self._last_normalized = normalized
            self._last_change_at = moment
        self._snapshot_id += 1
        stable = False
        if normalized:
            if len(normalized) >= self.min_chars:
                if len(self._partials) >= 1 and normalized == self._partials[-1].normalized:
                    stable = True
                if moment - self._last_change_at >= self.stability_s:
                    stable = True
            elif moment - self._last_change_at >= self.stability_s:
                # A very short first stable snapshot is possible; the planner
                # enforces its own minimum character count.
                stable = True
        snapshot = Snapshot(
            text=text,
            normalized=normalized,
            snapshot_id=self._snapshot_id,
            stable=stable,
            at=moment,
        )
        self._partials.append(snapshot)
        if len(self._partials) > self.history:
            del self._partials[: len(self._partials) - self.history]
        return snapshot

    observe = add
    push = add
