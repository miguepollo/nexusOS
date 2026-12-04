from __future__ import annotations

import re

from app.core.errors import ApiError

URL_RE = re.compile(r"^https?://[^\s]{1,2000}$")


def clean_url(value: str | None) -> str | None:
    if value is None or not str(value).strip():
        return None
    url = str(value).strip()
    if not URL_RE.fullmatch(url):
        raise ApiError(400, "invalid_url", "Source URLs must start with http:// or https://.")
    return url


def render_markdown(project: dict, questions: list[dict], sources: list[dict]) -> str:
    lines = [f"# {project['title']}", ""]
    if project.get("description"):
        lines.extend([project["description"], ""])
    lines.extend(["## Questions", ""])
    if not questions:
        lines.append("No questions recorded.")
    else:
        for index, question in enumerate(questions, start=1):
            lines.append(f"{index}. {question['text']}")
    lines.extend(["", "## Sources", ""])
    if not sources:
        lines.append("No sources recorded.")
    else:
        for index, source in enumerate(sources, start=1):
            lines.extend([f"### {index}. {source['title']}", ""])
            lines.append(f"- Record id: `{source['id']}`")
            lines.append(f"- URL: {source['url'] or 'not recorded'}")
            lines.append(f"- Retrieved: {source['retrieved_at'] or 'not recorded'}")
            if source.get("notes"):
                lines.extend(["", source["notes"]])
            lines.append("")
    lines.extend(
        [
            "## Notes on this export",
            "",
            "This report contains only material stored in NEXUS. It does not add citations, sources, or factual claims that were not recorded.",
            "",
        ]
    )
    return "\n".join(lines)


def filename_for(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", title).strip("-") or "research"
    return f"{cleaned[:80]}.md"
