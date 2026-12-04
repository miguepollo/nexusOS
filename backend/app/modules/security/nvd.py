from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from app.core import http as http_client
from app.core.clock import iso, iso_after, utcnow
from app.core.db import Database

NVD_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"
SEVERITIES = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
RECENT_LIMIT = 100
# One NVD page has to stay under the shared HTTP client's 2MB body cap.
RECENT_PAGE = 200
# Six hours usually contains the newest 100 and still fits in one page.
# Wider windows are only used when a shorter window has fewer than 100 CVEs.
RECENT_WINDOWS = (
    timedelta(hours=6),
    timedelta(days=7),
    timedelta(days=30),
    timedelta(days=90),
)
RECENT_CACHE_KEY = "recent:100"
RECENT_CACHE_HOURS = 6
_recent_lock = threading.Lock()


def search_cves(
    db: Database,
    *,
    cve_id: str | None,
    keyword: str | None,
    severity: str | None,
    offset: int,
    api_key: str,
    min_interval: float,
    last_request_at: list[float],
) -> dict:
    params: dict[str, str | int] = {"resultsPerPage": 20, "startIndex": offset}
    if cve_id:
        params["cveId"] = cve_id
    if keyword:
        params["keywordSearch"] = keyword
    if severity:
        params["cvssV3Severity"] = severity
    cache_key = json.dumps(params, sort_keys=True)
    cached = _cache_get(db, cache_key)
    if cached is not None:
        return {**cached, "cached": True, "available": True, "provider": "NVD", "error": ""}
    if _rate_limited(api_key, min_interval, last_request_at):
        return _down("NVD rate limit reached. Try again in a few seconds or add an API key in Settings.")
    decoded, error = _nvd_get(params, api_key, last_request_at)
    if error is not None:
        return error
    result = {
        "provider": "NVD",
        "total": int(decoded.get("totalResults") or 0),
        "results": _rows(decoded),
    }
    _cache_put(db, cache_key, result, hours=24 if cve_id and not keyword else 6)
    return {**result, "cached": False, "available": True, "error": ""}


def recent_cves(
    db: Database,
    *,
    api_key: str,
    min_interval: float,
    last_request_at: list[float],
) -> dict:
    """Return the newest published CVEs, cached for several hours.

    NVD has no sort parameter and returns a publication window oldest first.
    A cold lookup therefore uses the shortest window that can hold the newest
    100. When that page is only the oldest slice of a larger window, the next
    request jumps to the last page. It does not walk the rest of the catalog.
    """
    cached = _cache_get(db, RECENT_CACHE_KEY)
    if cached is not None:
        return {**cached, "cached": True, "available": True, "provider": "NVD", "error": ""}
    with _recent_lock:
        cached = _cache_get(db, RECENT_CACHE_KEY)
        if cached is not None:
            return {**cached, "cached": True, "available": True, "provider": "NVD", "error": ""}
        if _rate_limited(api_key, min_interval, last_request_at):
            return _down("NVD rate limit reached. Try again in a few seconds or add an API key in Settings.")
        collected: list[dict] = []
        for index, window in enumerate(RECENT_WINDOWS):
            rows, error = _load_window(
                window,
                api_key=api_key,
                min_interval=min_interval,
                last_request_at=last_request_at,
                wait_first=index > 0,
            )
            if error is not None:
                return error
            collected = rows
            if len(collected) >= RECENT_LIMIT:
                break
        results = _newest(collected, RECENT_LIMIT)
        result = {"provider": "NVD", "total": len(results), "results": results}
        _cache_put(db, RECENT_CACHE_KEY, result, hours=RECENT_CACHE_HOURS)
        return {**result, "cached": False, "available": True, "error": ""}


def _load_window(
    window: timedelta,
    *,
    api_key: str,
    min_interval: float,
    last_request_at: list[float],
    wait_first: bool,
) -> tuple[list[dict] | None, dict | None]:
    if wait_first:
        _wait_for_slot(api_key, min_interval, last_request_at)
    params = _window_params(window, start_index=0, per_page=RECENT_PAGE)
    decoded, error = _nvd_get(params, api_key, last_request_at)
    if error is not None and _oversized(error):
        _wait_for_slot(api_key, min_interval, last_request_at)
        params = {**params, "resultsPerPage": RECENT_LIMIT}
        decoded, error = _nvd_get(params, api_key, last_request_at)
    if error is not None or decoded is None:
        return None, error or _down("NVD returned a response that could not be read.")
    total = _total(decoded)
    rows = _rows(decoded)
    if total <= len(rows):
        return rows, None
    _wait_for_slot(api_key, min_interval, last_request_at)
    tail = {
        **params,
        "startIndex": max(total - RECENT_LIMIT, 0),
        "resultsPerPage": min(RECENT_LIMIT, 2000),
    }
    decoded, error = _nvd_get(tail, api_key, last_request_at)
    if error is not None or decoded is None:
        return None, error or _down("NVD returned a response that could not be read.")
    return _rows(decoded), None


def _window_params(window: timedelta, *, start_index: int, per_page: int) -> dict[str, str | int]:
    end = utcnow()
    start = end - window
    return {
        "pubStartDate": _nvd_stamp(start),
        "pubEndDate": _nvd_stamp(end),
        "resultsPerPage": min(max(per_page, 1), 2000),
        "startIndex": max(start_index, 0),
    }


def _nvd_stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000")


def _nvd_get(
    params: dict[str, str | int],
    api_key: str,
    last_request_at: list[float],
) -> tuple[dict | None, dict | None]:
    headers = {}
    if api_key:
        headers["apiKey"] = api_key
    url = f"{NVD_URL}?{urlencode(params)}"
    started = _monotonic()
    try:
        status, payload = http_client.request_bytes(url, headers=headers, timeout=15)
    except ConnectionError as exc:
        return None, _down(str(exc))
    last_request_at[:] = [started]
    if status != 200:
        message = "NVD returned an error."
        if status == 404:
            message = "NVD did not find that CVE."
        elif status in {403, 429}:
            message = "NVD rate limit reached. Add an API key in Settings or try later."
        return None, _down(message)
    try:
        decoded = json.loads(payload.decode("utf-8"))
    except json.JSONDecodeError:
        return None, _down("NVD returned a response that could not be read.")
    if not isinstance(decoded, dict):
        return None, _down("NVD returned a response that could not be read.")
    return decoded, None


def _rows(decoded: dict) -> list[dict]:
    rows = []
    for item in decoded.get("vulnerabilities") or []:
        normalized = _normalize(item)
        if normalized is not None:
            rows.append(normalized)
    return rows


def _total(decoded: dict) -> int:
    raw = decoded.get("totalResults")
    if isinstance(raw, bool) or raw is None:
        return 0
    try:
        return max(int(raw), 0)
    except (TypeError, ValueError):
        return 0


def _newest(items: list[dict], limit: int) -> list[dict]:
    ordered = sorted(
        items,
        key=lambda item: (str(item.get("published") or ""), str(item.get("id") or "")),
        reverse=True,
    )
    chosen: list[dict] = []
    seen: set[str] = set()
    for item in ordered:
        cve_id = str(item.get("id") or "")
        if not cve_id or cve_id in seen:
            continue
        seen.add(cve_id)
        chosen.append(item)
        if len(chosen) >= limit:
            break
    return chosen


def _normalize(item: object) -> dict | None:
    if not isinstance(item, dict):
        return None
    cve = item.get("cve")
    if not isinstance(cve, dict) or not cve.get("id"):
        return None
    description = ""
    for entry in cve.get("descriptions") or []:
        if isinstance(entry, dict) and entry.get("lang") == "en":
            description = str(entry.get("value") or "")
            break
    score = None
    severity = None
    metrics = cve.get("metrics") if isinstance(cve.get("metrics"), dict) else {}
    for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
        bucket = metrics.get(key) or []
        if bucket and isinstance(bucket[0], dict):
            data = bucket[0].get("cvssData") or {}
            score = data.get("baseScore")
            severity = data.get("baseSeverity") or bucket[0].get("baseSeverity")
            break
    reference = None
    references = cve.get("references") or []
    if references and isinstance(references[0], dict):
        reference = references[0].get("url")
    cve_id = str(cve["id"])
    return {
        "id": cve_id,
        "published": cve.get("published"),
        "updated": cve.get("lastModified"),
        "description": description,
        "severity": severity,
        "score": score,
        "source_url": f"https://nvd.nist.gov/vuln/detail/{cve_id}",
        "reference_url": reference,
        "provider": "NVD",
    }


def _cache_get(db: Database, key: str) -> dict | None:
    row = db.query_one(
        "SELECT payload, expires_at FROM cve_cache WHERE cache_key = ?",
        (key,),
    )
    if row is None or row["expires_at"] < iso():
        return None
    return json.loads(row["payload"])


def _cache_put(db: Database, key: str, payload: dict, hours: int) -> None:
    db.execute(
        "INSERT INTO cve_cache (cache_key, payload, fetched_at, expires_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(cache_key) DO UPDATE SET payload = excluded.payload, "
        "fetched_at = excluded.fetched_at, expires_at = excluded.expires_at",
        (key, json.dumps(payload), iso(), iso_after(hours * 3600)),
    )


def _down(message: str) -> dict:
    return {
        "available": False,
        "provider": "NVD",
        "cached": False,
        "error": message[:300],
        "results": [],
        "total": 0,
    }


def _oversized(error: dict) -> bool:
    return "size limit" in str(error.get("error") or "")


def _request_interval(api_key: str, min_interval: float) -> float:
    return 0.7 if api_key else max(min_interval, 6)


def _rate_limited(api_key: str, min_interval: float, last_request_at: list[float]) -> bool:
    if not last_request_at:
        return False
    return _monotonic() - last_request_at[0] < _request_interval(api_key, min_interval)


def _wait_for_slot(api_key: str, min_interval: float, last_request_at: list[float]) -> None:
    if not last_request_at:
        return
    remaining = _request_interval(api_key, min_interval) - (_monotonic() - last_request_at[0])
    if remaining > 0:
        time.sleep(remaining)


def _monotonic() -> float:
    return time.monotonic()
