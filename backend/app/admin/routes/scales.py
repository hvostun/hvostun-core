import json
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import col, func, select

from app.admin.deps import SessionDep, has_permission, require_permission
from app.admin.templating import PAGE_SIZE, cell, list_context, templates
from app.models import Scale, ScaleType, User
from app.models.catalog_immutability import (
    DomainValueValidationError,
    JSONBValidationError,
)
from app.pagination import execute_page, page_window
from app.services import catalog
from app.services.permissions import Permission

router = APIRouter()


def _format_config(config: object) -> str:
    if not config:
        return ""
    return json.dumps(config, ensure_ascii=False, indent=2)


def _parse_config(raw: str) -> dict[str, object] | None:
    text = raw.strip()
    if not text:
        return None
    parsed = json.loads(text)
    if not isinstance(parsed, dict):
        raise ValueError("Конфигурация должна быть JSON-объектом")
    return parsed


def _scale_detail_response(
    request: Request,
    user: User,
    scale: Scale,
    *,
    error: str | None = None,
    status_code: int = 200,
    form: dict[str, str] | None = None,
) -> Any:
    return templates.TemplateResponse(
        request,
        "scale_detail.html",
        {
            "user": user,
            "scale": scale,
            "can_edit": has_permission(request, Permission.SCALES_EDIT),
            "scale_types": [item.value for item in ScaleType],
            "config_text": form["config"] if form else _format_config(scale.config),
            "form_name": form["name"] if form else scale.name,
            "form_description": (
                form["description"] if form else (scale.description or "")
            ),
            "form_type": form["type"] if form else scale.type,
            "error": error,
        },
        status_code=status_code,
    )


@router.get("/scales")
def scales_page(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SCALES_VIEW)],
    page: int = 1,
    name: str = "",
    type: str = "",
) -> Any:
    offset, limit, page = page_window(page, PAGE_SIZE)
    filters: list[Any] = []
    if name:
        filters.append(col(Scale.name).ilike(f"%{name}%"))
    if type:
        filters.append(Scale.type == type)
    count_stmt = select(func.count()).select_from(Scale)
    stmt = select(Scale)
    if filters:
        count_stmt = count_stmt.where(*filters)
        stmt = stmt.where(*filters)
    rows, count = execute_page(
        session,
        count_stmt,
        stmt.order_by(col(Scale.name), col(Scale.created_at)),
        offset=offset,
        limit=limit,
    )
    return templates.TemplateResponse(
        request,
        "list.html",
        list_context(
            request=request,
            user=user,
            title="Шкалы",
            columns=[
                {"key": "name", "label": "Шкала"},
                {"key": "type", "label": "Тип данных"},
                {"key": "config", "label": "Легенда"},
            ],
            rows=[
                {
                    "href": f"/scales/{row.id}",
                    "cells": {
                        "name": cell(row.name),
                        "type": cell(row.type),
                        "config": cell(_format_config(row.config)),
                    },
                }
                for row in rows
            ],
            count=count,
            page=page,
            filters=[
                {"name": "name", "label": "Шкала", "value": name},
                {"name": "type", "label": "Тип данных", "value": type},
            ],
            filter_values={"name": name, "type": type},
        ),
    )


@router.get("/scales/{scale_id}")
def scale_detail(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SCALES_VIEW)],
    scale_id: uuid.UUID,
) -> Any:
    try:
        scale = catalog.get_scale(session, scale_id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return _scale_detail_response(request, user, scale)


@router.post("/scales/{scale_id}")
def scale_update(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SCALES_EDIT)],
    scale_id: uuid.UUID,
    name: str = Form(""),
    description: str = Form(""),
    type: str = Form(""),
    config: str = Form(""),
) -> Any:
    try:
        scale = catalog.get_scale(session, scale_id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    form = {
        "name": name,
        "description": description,
        "type": type,
        "config": config,
    }
    if not name.strip():
        return _scale_detail_response(
            request,
            user,
            scale,
            error="Название обязательно",
            status_code=400,
            form=form,
        )
    try:
        scale_type = ScaleType(type)
        parsed_config = _parse_config(config)
        catalog.update_scale(
            session,
            scale_id,
            name=name.strip(),
            description=description.strip() or None,
            type=scale_type,
            config=parsed_config,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        return _scale_detail_response(
            request,
            user,
            scale,
            error=str(exc),
            status_code=400,
            form=form,
        )
    except (JSONBValidationError, DomainValueValidationError) as exc:
        session.rollback()
        return _scale_detail_response(
            request,
            user,
            scale,
            error=str(exc),
            status_code=400,
            form=form,
        )
    return RedirectResponse(f"/scales/{scale_id}", status_code=303)
