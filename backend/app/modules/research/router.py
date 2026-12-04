from __future__ import annotations

from uuid import uuid4

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from app.api.deps import Actor, Ctx
from app.core.clock import iso
from app.core.db import as_dict
from app.core.errors import ApiError
from app.core.events import Event
from app.modules.research.export import clean_url, filename_for, render_markdown

router = APIRouter(prefix="/api/v1/research", tags=["research"])


class ProjectBody(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=8000)


class QuestionBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class SourceBody(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    url: str | None = None
    notes: str = Field(default="", max_length=8000)
    mark_retrieved: bool = False


class DeleteBody(BaseModel):
    confirmation_id: str


@router.get("/projects", summary="Research projects")
def list_projects(ctx: Ctx) -> dict:
    rows = ctx.db.query("SELECT * FROM research_projects ORDER BY updated_at DESC")
    return {"projects": [dict(row) for row in rows]}


@router.post("/projects", summary="Create a research project")
def create_project(body: ProjectBody, ctx: Ctx) -> dict:
    now = iso()
    project_id = str(uuid4())
    ctx.db.execute(
        "INSERT INTO research_projects (id, title, description, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
        (project_id, body.title.strip(), body.description.strip(), now, now),
    )
    return _project(ctx, project_id)


@router.get("/projects/{project_id}", summary="One research project with questions and sources")
def get_project(project_id: str, ctx: Ctx) -> dict:
    return _project(ctx, project_id)


@router.patch("/projects/{project_id}", summary="Update a research project")
def update_project(project_id: str, body: ProjectBody, ctx: Ctx) -> dict:
    _require(ctx, project_id)
    ctx.db.execute(
        "UPDATE research_projects SET title = ?, description = ?, updated_at = ? WHERE id = ?",
        (body.title.strip(), body.description.strip(), iso(), project_id),
    )
    return _project(ctx, project_id)


@router.delete("/projects/{project_id}", summary="Delete a project and its stored notes")
def delete_project(project_id: str, body: DeleteBody, ctx: Ctx, actor: Actor) -> dict:
    _require(ctx, project_id)
    ctx.confirmations.consume(body.confirmation_id, "research.project.delete", project_id, actor)
    ctx.db.execute("DELETE FROM research_questions WHERE project_id = ?", (project_id,))
    ctx.db.execute("DELETE FROM research_sources WHERE project_id = ?", (project_id,))
    ctx.db.execute("DELETE FROM research_projects WHERE id = ?", (project_id,))
    ctx.audit.record(actor, "research.project.delete", project_id, "ok", confirmation_id=body.confirmation_id)
    return {"deleted": project_id}


@router.post("/projects/{project_id}/questions", summary="Add a research question")
def add_question(project_id: str, body: QuestionBody, ctx: Ctx) -> dict:
    _require(ctx, project_id)
    question_id = str(uuid4())
    ctx.db.execute(
        "INSERT INTO research_questions (id, project_id, text, created_at) VALUES (?, ?, ?, ?)",
        (question_id, project_id, body.text.strip(), iso()),
    )
    _touch(ctx, project_id)
    return _project(ctx, project_id)


@router.delete("/questions/{question_id}", summary="Delete a research question")
def delete_question(question_id: str, ctx: Ctx) -> dict:
    row = ctx.db.query_one("SELECT project_id FROM research_questions WHERE id = ?", (question_id,))
    if row is None:
        raise ApiError(404, "not_found", "Question not found.")
    ctx.db.execute("DELETE FROM research_questions WHERE id = ?", (question_id,))
    _touch(ctx, row["project_id"])
    return {"deleted": question_id}


@router.post("/projects/{project_id}/sources", summary="Add a source record")
def add_source(project_id: str, body: SourceBody, ctx: Ctx) -> dict:
    _require(ctx, project_id)
    source_id = str(uuid4())
    retrieved = iso() if body.mark_retrieved else None
    ctx.db.execute(
        "INSERT INTO research_sources (id, project_id, title, url, retrieved_at, notes, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (source_id, project_id, body.title.strip(), clean_url(body.url), retrieved, body.notes.strip(), iso()),
    )
    _touch(ctx, project_id)
    return _project(ctx, project_id)


@router.delete("/sources/{source_id}", summary="Delete a source record")
def delete_source(source_id: str, ctx: Ctx) -> dict:
    row = ctx.db.query_one("SELECT project_id FROM research_sources WHERE id = ?", (source_id,))
    if row is None:
        raise ApiError(404, "not_found", "Source not found.")
    ctx.db.execute("DELETE FROM research_sources WHERE id = ?", (source_id,))
    _touch(ctx, row["project_id"])
    return {"deleted": source_id}


@router.get("/projects/{project_id}/export", summary="Markdown export of stored research material")
def export_project(project_id: str, ctx: Ctx) -> Response:
    project = _project(ctx, project_id)
    body = render_markdown(project, project["questions"], project["sources"])
    ctx.bus.publish(
        Event(
            name="research.report.generated",
            source="research",
            payload={"id": project_id, "title": project["title"]},
            persist=True,
        )
    )
    return Response(
        content=body,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename_for(project["title"])}"'},
    )


def _require(ctx: Ctx, project_id: str) -> dict:
    row = as_dict(ctx.db.query_one("SELECT * FROM research_projects WHERE id = ?", (project_id,)))
    if row is None:
        raise ApiError(404, "not_found", "Research project not found.")
    return row


def _touch(ctx: Ctx, project_id: str) -> None:
    ctx.db.execute("UPDATE research_projects SET updated_at = ? WHERE id = ?", (iso(), project_id))


def _project(ctx: Ctx, project_id: str) -> dict:
    project = _require(ctx, project_id)
    questions = ctx.db.query(
        "SELECT * FROM research_questions WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    )
    sources = ctx.db.query(
        "SELECT * FROM research_sources WHERE project_id = ? ORDER BY created_at",
        (project_id,),
    )
    project["questions"] = [dict(row) for row in questions]
    project["sources"] = [dict(row) for row in sources]
    return project
