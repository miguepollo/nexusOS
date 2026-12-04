from __future__ import annotations

import json
from datetime import timedelta
from uuid import uuid4

from app.core.clock import iso, iso_after, utcnow
from app.core.db import Database, as_dict
from app.core.errors import ApiError
from app.core.events import Event, EventBus

SENSITIVE_ACTIONS = {
    "game.server.start",
    "game.server.stop",
    "game.server.backup",
    "game.server.delete",
    "network.discover",
    "research.project.delete",
    "media.item.delete",
    "ai.profile.delete",
    "ai.model.delete",
    "voice.plan.confirm",
}
NOTIFICATION_LEVELS = {"INFO", "WARNING", "CRITICAL"}
NOTIFICATION_LIMIT = 500


class AuditLog:
    def __init__(self, db: Database) -> None:
        self.db = db

    def record(
        self,
        actor: str,
        action: str,
        target: str,
        outcome: str,
        *,
        confirmation_id: str | None = None,
        details: dict | None = None,
    ) -> None:
        self.db.execute(
            "INSERT INTO audit_log (id, actor, action, target, outcome, confirmation_id, details, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                actor,
                action,
                target,
                outcome,
                confirmation_id,
                json.dumps(details or {}),
                iso(),
            ),
        )


class NotificationService:
    def __init__(self, db: Database, bus: EventBus) -> None:
        self.db = db
        self.bus = bus
        row = self.db.query_one("SELECT COUNT(*) AS n FROM notifications")
        self._stored = int(row["n"]) if row else 0

    def create(
        self,
        *,
        level: str,
        module_id: str,
        title: str,
        body: str,
        link: str | None = None,
        dedupe_key: str | None = None,
        dedupe_window_seconds: int | None = None,
    ) -> dict | None:
        if level not in NOTIFICATION_LEVELS:
            raise ApiError(500, "invalid_level", "Notification level is invalid.")
        if dedupe_key and dedupe_window_seconds:
            cutoff = iso(utcnow() - timedelta(seconds=dedupe_window_seconds))
            existing = self.db.query_one(
                "SELECT id FROM notifications WHERE dedupe_key = ? AND created_at > ?",
                (dedupe_key, cutoff),
            )
            if existing is not None:
                return None
        record = {
            "id": str(uuid4()),
            "level": level,
            "module_id": module_id,
            "title": title,
            "body": body,
            "link": link,
            "read": False,
            "dedupe_key": dedupe_key,
            "created_at": iso(),
        }
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO notifications (id, level, module_id, title, body, link, read, dedupe_key, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
                (
                    record["id"],
                    level,
                    module_id,
                    title,
                    body,
                    link,
                    dedupe_key,
                    record["created_at"],
                ),
            )
            stored = self._stored + 1
            if stored > NOTIFICATION_LIMIT:
                self.db.execute(
                    "DELETE FROM notifications WHERE rowid IN ("
                    "SELECT rowid FROM notifications ORDER BY created_at ASC LIMIT ?)",
                    (stored - NOTIFICATION_LIMIT,),
                )
                stored = NOTIFICATION_LIMIT
            self._stored = stored
        self.bus.publish(
            Event(name="notification.created", source=module_id, payload=record, persist=False)
        )
        return record

    def list_recent(self, *, limit: int, unread_only: bool) -> list[dict]:
        if unread_only:
            rows = self.db.query(
                "SELECT * FROM notifications WHERE read = 0 ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        else:
            rows = self.db.query(
                "SELECT * FROM notifications ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [_notification(row) for row in rows]

    def unread_count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS n FROM notifications WHERE read = 0")
        return int(row["n"]) if row else 0

    def mark_read(self, notification_id: str) -> None:
        cursor = self.db.execute(
            "UPDATE notifications SET read = 1 WHERE id = ?",
            (notification_id,),
        )
        if cursor.rowcount == 0:
            raise ApiError(404, "not_found", "Notification not found.")

    def mark_all_read(self) -> None:
        self.db.execute("UPDATE notifications SET read = 1 WHERE read = 0")


class ConfirmationService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create(self, *, action: str, target: str, summary: str, actor: str) -> dict:
        _reject_agent(actor)
        if action not in SENSITIVE_ACTIONS:
            raise ApiError(400, "not_sensitive", "That action does not use confirmation.")
        summary = summary.strip()
        if not summary or len(summary) > 300:
            raise ApiError(400, "invalid_summary", "Confirmation summary must be 1-300 characters.")
        if not target or len(target) > 300:
            raise ApiError(400, "invalid_target", "Confirmation target is missing.")
        record = {
            "id": str(uuid4()),
            "action": action,
            "target": target,
            "summary": summary,
            "status": "pending",
            "actor": actor,
            "created_at": iso(),
            "expires_at": iso_after(120),
        }
        self.db.execute(
            "INSERT INTO confirmations (id, action, target, summary, status, actor, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, 'pending', ?, ?, ?)",
            (
                record["id"],
                action,
                target,
                summary,
                actor,
                record["created_at"],
                record["expires_at"],
            ),
        )
        return record

    def approve(self, confirmation_id: str, actor: str) -> dict:
        _reject_agent(actor)
        row = self._row(confirmation_id)
        if row["actor"] != actor:
            raise ApiError(403, "forbidden", "This confirmation belongs to another actor.")
        if row["status"] != "pending":
            raise ApiError(409, "confirmation_used", "This confirmation is no longer pending.")
        if row["expires_at"] < iso():
            raise ApiError(428, "confirmation_expired", "Confirmation expired. Request it again.")
        self.db.execute(
            "UPDATE confirmations SET status = 'approved' WHERE id = ? AND status = 'pending'",
            (confirmation_id,),
        )
        updated = self._row(confirmation_id)
        return updated

    def consume(self, confirmation_id: str | None, action: str, target: str, actor: str) -> str:
        _reject_agent(actor)
        if not confirmation_id:
            raise ApiError(
                428,
                "confirmation_required",
                "This action needs confirmation.",
                {"action": action, "target": target},
            )
        row = self.db.query_one("SELECT * FROM confirmations WHERE id = ?", (confirmation_id,))
        if row is None or row["status"] != "approved":
            raise ApiError(
                428,
                "confirmation_required",
                "Approve the confirmation before continuing.",
                {"action": action, "target": target},
            )
        if row["actor"] != actor or row["action"] != action or row["target"] != target:
            raise ApiError(409, "confirmation_mismatch", "Confirmation does not match this action.")
        if row["expires_at"] < iso():
            raise ApiError(428, "confirmation_expired", "Confirmation expired. Request it again.")
        cursor = self.db.execute(
            "UPDATE confirmations SET status = 'consumed', consumed_at = ? "
            "WHERE id = ? AND status = 'approved'",
            (iso(), confirmation_id),
        )
        if cursor.rowcount != 1:
            raise ApiError(409, "confirmation_used", "This confirmation was already used.")
        return confirmation_id

    def _row(self, confirmation_id: str) -> dict:
        row = as_dict(self.db.query_one("SELECT * FROM confirmations WHERE id = ?", (confirmation_id,)))
        if row is None:
            raise ApiError(404, "not_found", "Confirmation not found.")
        return row


def _reject_agent(actor: str) -> None:
    if actor.startswith("agent:"):
        raise ApiError(
            403,
            "forbidden",
            "AI agents cannot perform write actions or confirm sensitive operations.",
        )


def _notification(row) -> dict:
    item = as_dict(row) or {}
    item["read"] = bool(item.get("read"))
    item.pop("dedupe_key", None)
    return item

