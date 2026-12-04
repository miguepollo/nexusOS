from __future__ import annotations

from fastapi.testclient import TestClient

from app.modules.media.csv_import import parse_metrics_csv
from app.modules.research.export import render_markdown
from tests.conftest import confirm


def test_markdown_export_uses_only_stored_material() -> None:
    body = render_markdown(
        {"title": "Notes", "description": "Stored only."},
        [{"text": "What happened?"}],
        [{"id": "s1", "title": "Manual note", "url": None, "retrieved_at": None, "notes": "Seen locally."}],
    )
    assert "Manual note" in body
    assert "not recorded" in body
    assert "What happened?" in body
    assert "does not add citations" in body


def test_research_project_export(client: TestClient) -> None:
    created = client.post(
        "/api/v1/research/projects",
        json={"title": "Local notes", "description": "Nothing fetched."},
    )
    project_id = created.json()["id"]
    client.post(f"/api/v1/research/projects/{project_id}/questions", json={"text": "Where is the log?"})
    client.post(
        f"/api/v1/research/projects/{project_id}/sources",
        json={"title": "Notebook", "url": None, "notes": "Page 2", "mark_retrieved": False},
    )
    exported = client.get(f"/api/v1/research/projects/{project_id}/export")
    assert exported.status_code == 200
    assert "Notebook" in exported.text
    assert "not recorded" in exported.text
    bad_url = client.post(
        f"/api/v1/research/projects/{project_id}/sources",
        json={"title": "File", "url": "file:///etc/passwd"},
    )
    assert bad_url.status_code == 400
    confirmation_id = confirm(client, "research.project.delete", project_id, "Delete project")
    deleted = client.request(
        "DELETE",
        f"/api/v1/research/projects/{project_id}",
        json={"confirmation_id": confirmation_id},
    )
    assert deleted.status_code == 200


def test_csv_preserves_missing_metrics() -> None:
    rows = parse_metrics_csv(
        "video_id,metric_date,views,likes,comments,watch_minutes\nabc,2026-01-02,10,,3,\n",
        "sample.csv",
    )
    assert rows[0]["views"] == 10
    assert rows[0]["likes"] is None
    assert rows[0]["watch_minutes"] is None


def test_media_import_and_compare(client: TestClient) -> None:
    created = client.post(
        "/api/v1/media/items",
        json={"kind": "video", "title": "Pilot", "status": "editing", "planned_on": "2026-11-04", "tags": ["draft"]},
    )
    assert created.status_code == 200, created.text
    item_id = created.json()["id"]
    csv_text = (
        "video_id,metric_date,views,likes,comments,watch_minutes\n"
        f"{item_id},2026-11-01,100,,4,\n"
        f"{item_id},2026-11-02,40,2,1,8.5\n"
    )
    imported = client.post("/api/v1/media/metrics/import", json={"filename": "manual.csv", "csv_text": csv_text})
    assert imported.status_code == 200, imported.text
    assert imported.json()["imported"] == 2
    compared = client.get("/api/v1/media/metrics/compare", params={"video_id": item_id})
    metrics = compared.json()["metrics"]
    assert metrics["views"]["sum_of_recorded"] == 140
    assert metrics["likes"]["missing_count"] == 1
    assert metrics["likes"]["sum_of_recorded"] == 2
    assert metrics["watch_minutes"]["points"][0]["value"] is None
    calendar = client.get("/api/v1/media/calendar", params={"month": "2026-11"})
    assert any(item["id"] == item_id for item in calendar.json()["items"])
