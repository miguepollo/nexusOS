from __future__ import annotations

import csv
import io
import re

from app.core.errors import ApiError

REQUIRED = ("video_id", "metric_date", "views", "likes", "comments", "watch_minutes")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_ROWS = 5000


def parse_metrics_csv(text: str, source_name: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ApiError(400, "invalid_csv", "CSV is missing a header row.")
    fields = [name.strip() for name in reader.fieldnames]
    missing = [name for name in REQUIRED if name not in fields]
    if missing:
        raise ApiError(400, "invalid_csv", "CSV is missing required columns.", {"missing": missing})
    rows = []
    for index, row in enumerate(reader, start=2):
        if index > MAX_ROWS + 1:
            raise ApiError(400, "csv_too_large", "CSV imports are limited to 5000 rows.")
        video_id = (row.get("video_id") or "").strip()
        metric_date = (row.get("metric_date") or "").strip()
        if not video_id or not DATE_RE.fullmatch(metric_date):
            raise ApiError(400, "invalid_csv", f"Row {index} needs a video_id and YYYY-MM-DD metric_date.")
        source = (row.get("source") or f"csv:{source_name}").strip()[:200]
        rows.append(
            {
                "video_id": video_id[:200],
                "metric_date": metric_date,
                "views": _optional_int(row.get("views"), "views", index),
                "likes": _optional_int(row.get("likes"), "likes", index),
                "comments": _optional_int(row.get("comments"), "comments", index),
                "watch_minutes": _optional_float(row.get("watch_minutes"), index),
                "source": source or f"csv:{source_name}",
            }
        )
    return rows


def compare_points(rows: list[dict]) -> dict:
    fields = ("views", "likes", "comments", "watch_minutes")
    metrics = {}
    for field in fields:
        present = [row[field] for row in rows if row[field] is not None]
        metrics[field] = {
            "points": [{"date": row["metric_date"], "value": row[field], "source": row["source"]} for row in rows],
            "missing_count": sum(1 for row in rows if row[field] is None),
            "sum_of_recorded": sum(present) if present else None,
        }
    return metrics


def _optional_int(value: str | None, field: str, index: int) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = int(str(value).strip())
    except ValueError as exc:
        raise ApiError(400, "invalid_csv", f"Row {index} has a non-integer {field}.") from exc
    if number < 0:
        raise ApiError(400, "invalid_csv", f"Row {index} has a negative {field}.")
    return number


def _optional_float(value: str | None, index: int) -> float | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(str(value).strip())
    except ValueError as exc:
        raise ApiError(400, "invalid_csv", f"Row {index} has a non-numeric watch_minutes.") from exc
    if number < 0:
        raise ApiError(400, "invalid_csv", f"Row {index} has a negative watch_minutes.")
    return number
