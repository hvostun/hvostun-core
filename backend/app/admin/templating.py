from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.admin.markdown import markdown_filter
from app.models import User
from app.pagination import DEFAULT_PAGE_SIZE, page_count
from app.services.permissions import Permission


def _template_context(request: Request) -> dict[str, Any]:
    def _can(permission_code: str) -> bool:
        stored: object = getattr(request.state, "permissions", frozenset())
        if not isinstance(stored, frozenset):
            return False
        try:
            return Permission(permission_code) in stored
        except ValueError:
            return False

    return {
        "csrf_token": getattr(request.state, "csrf_token", ""),
        "pending_recommendation_count": getattr(
            request.state, "pending_recommendation_count", 0
        ),
        "can": _can,
    }


templates = Jinja2Templates(
    directory=str(Path(__file__).resolve().parent / "templates"),
    context_processors=[_template_context],
)
templates.env.filters["markdown"] = markdown_filter
PAGE_SIZE = DEFAULT_PAGE_SIZE


def cell(value: object) -> str:
    return "" if value is None else str(value)


def filter_qs(values: dict[str, str]) -> str:
    return urlencode({key: value for key, value in values.items() if value})


def list_context(
    *,
    request: Request,
    user: User,
    title: str,
    columns: list[dict[str, str]],
    rows: list[dict[str, Any]],
    count: int,
    page: int,
    filters: Sequence[Mapping[str, Any]],
    filter_values: dict[str, str],
    create_href: str | None = None,
    create_label: str | None = None,
    link_key: str | None = None,
    notice: str | None = None,
    notice_href: str | None = None,
) -> dict[str, Any]:
    return {
        "request": request,
        "user": user,
        "title": title,
        "columns": columns,
        "rows": rows,
        "count": count,
        "page": page,
        "pages": page_count(count, PAGE_SIZE),
        "filters": filters,
        "filter_qs": filter_qs(filter_values),
        "create_href": create_href,
        "create_label": create_label,
        "link_key": link_key,
        "notice": notice,
        "notice_href": notice_href,
    }
