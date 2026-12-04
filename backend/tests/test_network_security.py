from __future__ import annotations

import json
from datetime import datetime
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from app.core.netpolicy import assert_diagnose_ip, assert_discover_cidr
from app.core.errors import ApiError
from app.modules.security.nvd import RECENT_LIMIT, RECENT_PAGE


def test_scope_rejects_public_and_oversized_ranges() -> None:
    try:
        assert_diagnose_ip("8.8.8.8", ["8.8.8.8/32"])
    except ApiError as exc:
        assert exc.code == "out_of_scope"
    else:
        raise AssertionError("public address was accepted")
    try:
        assert_discover_cidr("10.0.0.0/8", ["10.0.0.0/8"])
    except ApiError as exc:
        assert exc.code == "range_too_large"
    else:
        raise AssertionError("oversized range was accepted")
    try:
        assert_diagnose_ip("10.1.2.3", [])
    except ApiError as exc:
        assert exc.code == "allowlist_empty"
    else:
        raise AssertionError("empty allowlist was accepted")


def test_diagnose_api_rejects_public_targets(client: TestClient) -> None:
    response = client.post("/api/v1/network/diagnose", json={"address": "8.8.8.8", "port": 53})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "out_of_scope"
    huge = client.post(
        "/api/v1/network/discover",
        json={"cidr": "10.0.0.0/8", "ports": [80], "confirmation_id": "missing"},
    )
    assert huge.status_code == 400
    assert huge.json()["error"]["code"] == "range_too_large"


def test_allowlisted_loopback_diagnostic(client: TestClient) -> None:
    saved = client.put("/api/v1/settings/network.allowed_cidrs", json={"value": ["127.0.0.0/8"]})
    assert saved.status_code == 200
    checked = client.post("/api/v1/network/diagnose", json={"address": "127.0.0.1", "port": 1})
    assert checked.status_code == 200
    assert checked.json()["reachable"] is False
    interfaces = client.get("/api/v1/network/interfaces")
    assert interfaces.status_code == 200
    assert interfaces.json()["available"] is True


def test_cve_search_caches_and_survives_provider_failure(client: TestClient, monkeypatch) -> None:
    calls = {"n": 0}

    def fake(url, **kwargs):
        calls["n"] += 1
        assert "apiKey" not in url
        payload = {
            "totalResults": 1,
            "vulnerabilities": [
                {
                    "cve": {
                        "id": "CVE-2024-12345",
                        "published": "2024-01-01T00:00:00.000",
                        "lastModified": "2024-02-01T00:00:00.000",
                        "descriptions": [{"lang": "en", "value": "Example issue."}],
                        "metrics": {
                            "cvssMetricV31": [{"cvssData": {"baseScore": 9.8, "baseSeverity": "CRITICAL"}}]
                        },
                        "references": [{"url": "https://example.test/advisory"}],
                    }
                }
            ],
        }
        return 200, json.dumps(payload).encode()

    monkeypatch.setattr("app.core.http.request_bytes", fake)
    first = client.get("/api/v1/security/cves", params={"cve_id": "CVE-2024-12345"})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["results"][0]["score"] == 9.8
    assert body["results"][0]["provider"] == "NVD"
    assert body["results"][0]["source_url"].endswith("CVE-2024-12345")
    second = client.get("/api/v1/security/cves", params={"cve_id": "CVE-2024-12345"})
    assert second.json()["cached"] is True
    assert calls["n"] == 1

    def broken(url, **kwargs):
        raise ConnectionError("offline")

    monkeypatch.setattr("app.core.http.request_bytes", broken)
    failed = client.get("/api/v1/security/cves", params={"keyword": "openssl"})
    assert failed.status_code == 200
    assert failed.json()["available"] is False
    assert client.get("/health").status_code == 200


def _cve_record(index: int) -> dict:
    day = 1 + (index // 24)
    hour = index % 24
    minute = index % 60
    published = f"2024-05-{day:02d}T{hour:02d}:{minute:02d}:00.000"
    return {
        "cve": {
            "id": f"CVE-2024-{index + 10000}",
            "published": published,
            "lastModified": published,
            "descriptions": [{"lang": "en", "value": f"Issue {index}."}],
            "metrics": {"cvssMetricV31": [{"cvssData": {"baseScore": 7.5, "baseSeverity": "HIGH"}}]},
            "references": [{"url": "https://example.test/advisory"}],
        }
    }


def _query(url: str) -> dict[str, str]:
    parsed = parse_qs(urlparse(url).query)
    return {key: values[0] for key, values in parsed.items()}


def _window_days(query: dict[str, str]) -> float:
    stamp = "%Y-%m-%dT%H:%M:%S.000"
    start = datetime.strptime(query["pubStartDate"], stamp)
    end = datetime.strptime(query["pubEndDate"], stamp)
    return (end - start).total_seconds() / 86400


def test_recent_cves_returns_at_most_100_newest_first_and_survives_provider_failure(
    client: TestClient, monkeypatch
) -> None:
    def broken(url, **kwargs):
        raise ConnectionError("offline")

    monkeypatch.setattr("app.core.http.request_bytes", broken)
    failed = client.get("/api/v1/security/cves/recent")
    assert failed.status_code == 200, failed.text
    assert failed.json()["available"] is False
    assert failed.json()["results"] == []
    assert client.get("/health").status_code == 200
    watched = client.post("/api/v1/security/watchlist", json={"cve_id": "CVE-2024-12345", "note": "kept"})
    assert watched.status_code == 200, watched.text
    search = client.get("/api/v1/security/cves", params={"keyword": "openssl"})
    assert search.status_code == 200, search.text
    assert search.json()["available"] is False

    total = RECENT_PAGE + 150
    catalog = [_cve_record(index) for index in range(total)]
    calls: list[dict[str, str]] = []

    def fake(url, **kwargs):
        query = _query(url)
        calls.append(query)
        assert "pubStartDate" in query and "pubEndDate" in query
        assert int(query["resultsPerPage"]) <= 2000
        start = int(query.get("startIndex", "0"))
        per_page = int(query["resultsPerPage"])
        page = list(reversed(catalog[start : start + per_page]))
        payload = {"totalResults": total, "vulnerabilities": page}
        return 200, json.dumps(payload).encode()

    monkeypatch.setattr("app.modules.security.nvd.time.sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.core.http.request_bytes", fake)
    first = client.get("/api/v1/security/cves/recent")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["available"] is True
    assert len(body["results"]) <= RECENT_LIMIT
    assert len(body["results"]) == RECENT_LIMIT
    published = [item["published"] for item in body["results"]]
    assert published == sorted(published, reverse=True)
    assert body["results"][0]["id"] == f"CVE-2024-{10000 + total - 1}"
    assert body["results"][-1]["id"] == f"CVE-2024-{10000 + total - RECENT_LIMIT}"
    assert body["results"][0]["source_url"].endswith(body["results"][0]["id"])
    assert body["results"][0]["score"] == 7.5
    assert len(calls) == 2
    assert int(calls[0]["startIndex"]) == 0
    assert int(calls[0]["resultsPerPage"]) == RECENT_PAGE
    assert int(calls[1]["startIndex"]) == total - RECENT_LIMIT
    assert int(calls[1]["resultsPerPage"]) == RECENT_LIMIT
    assert calls[0]["pubStartDate"] == calls[1]["pubStartDate"]
    assert calls[0]["pubEndDate"] == calls[1]["pubEndDate"]
    assert _window_days(calls[0]) < 1

    monkeypatch.setattr("app.core.http.request_bytes", broken)
    second = client.get("/api/v1/security/cves/recent")
    assert second.status_code == 200, second.text
    assert second.json()["cached"] is True
    assert second.json()["available"] is True
    assert [item["id"] for item in second.json()["results"]] == [item["id"] for item in body["results"]]
    assert len(calls) == 2


def test_recent_cves_one_request_when_the_window_fits(client: TestClient, monkeypatch) -> None:
    calls = {"n": 0}

    def fake(url, **kwargs):
        calls["n"] += 1
        query = _query(url)
        assert _window_days(query) < 1
        count = 130
        payload = {
            "totalResults": count,
            "vulnerabilities": list(reversed([_cve_record(index) for index in range(count)])),
        }
        return 200, json.dumps(payload).encode()

    monkeypatch.setattr("app.core.http.request_bytes", fake)
    response = client.get("/api/v1/security/cves/recent")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["results"]) == RECENT_LIMIT
    published = [item["published"] for item in body["results"]]
    assert published == sorted(published, reverse=True)
    assert body["results"][0]["id"] == "CVE-2024-10129"
    assert calls["n"] == 1
    again = client.get("/api/v1/security/cves/recent")
    assert again.json()["cached"] is True
    assert calls["n"] == 1


def test_recent_cves_widen_until_the_window_is_exhausted(client: TestClient, monkeypatch) -> None:
    calls: list[float] = []

    def fake(url, **kwargs):
        query = _query(url)
        days = _window_days(query)
        calls.append(days)
        if days < 1:
            count = 3
        elif days < 10:
            count = 10
        elif days < 40:
            count = 40
        else:
            count = 8
        start = int(query.get("startIndex", "0"))
        per_page = int(query["resultsPerPage"])
        page = list(reversed([_cve_record(index) for index in range(count)]))[start : start + per_page]
        return 200, json.dumps({"totalResults": count, "vulnerabilities": page}).encode()

    monkeypatch.setattr("app.modules.security.nvd.time.sleep", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("app.core.http.request_bytes", fake)
    response = client.get("/api/v1/security/cves/recent")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["available"] is True
    assert len(body["results"]) == 8
    assert len(body["results"]) <= RECENT_LIMIT
    published = [item["published"] for item in body["results"]]
    assert published == sorted(published, reverse=True)
    assert body["results"][0]["id"] == "CVE-2024-10007"
    assert len(calls) == 4
    assert calls[0] < 1
    assert 6 < calls[1] < 8
    assert 29 < calls[2] < 31
    assert 89 < calls[3] < 91


def test_watchlist_alerts_once(client: TestClient, monkeypatch) -> None:
    def fake(url, **kwargs):
        payload = {
            "totalResults": 1,
            "vulnerabilities": [
                {
                    "cve": {
                        "id": "CVE-2024-99999",
                        "published": "2024-01-01T00:00:00.000",
                        "lastModified": "2024-01-02T00:00:00.000",
                        "descriptions": [{"lang": "en", "value": "Watched."}],
                        "metrics": {"cvssMetricV31": [{"cvssData": {"baseScore": 8.1, "baseSeverity": "HIGH"}}]},
                    }
                }
            ],
        }
        return 200, json.dumps(payload).encode()

    monkeypatch.setattr("app.core.http.request_bytes", fake)
    saved = client.post("/api/v1/security/watchlist", json={"cve_id": "CVE-2024-99999", "note": "edge router"})
    assert saved.status_code == 200
    assert client.get("/api/v1/security/cves", params={"cve_id": "CVE-2024-99999"}).status_code == 200
    assert client.get("/api/v1/security/cves", params={"cve_id": "CVE-2024-99999"}).status_code == 200
    notes = client.get("/api/v1/notifications").json()["notifications"]
    matches = [item for item in notes if item["title"].startswith("CVE-2024-99999")]
    assert len(matches) == 1
