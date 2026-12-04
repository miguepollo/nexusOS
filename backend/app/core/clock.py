from __future__ import annotations

from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None = None) -> str:
    value = moment or utcnow()
    return value.replace(microsecond=0).isoformat()


def iso_after(seconds: int) -> str:
    return iso(utcnow() + timedelta(seconds=seconds))
