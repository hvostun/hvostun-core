import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import col, func, select

from app.admin.deps import SessionDep, has_permission, require_permission
from app.admin.templating import PAGE_SIZE, cell, list_context, templates
from app.models import Question, Scale, Survey, SurveyQuestion, SurveyVersion, User
from app.pagination import execute_page, page_window
from app.services import catalog
from app.services.permissions import Permission

router = APIRouter()


@router.get("/surveys")
def surveys_page(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SURVEYS_VIEW)],
    page: int = 1,
    name: str = "",
    description: str = "",
) -> Any:
    offset, limit, page = page_window(page, PAGE_SIZE)
    filters: list[Any] = []
    if name:
        filters.append(col(Survey.name).ilike(f"%{name}%"))
    if description:
        filters.append(col(Survey.description).ilike(f"%{description}%"))
    count_stmt = select(func.count()).select_from(Survey)
    stmt = (
        select(Survey, func.max(SurveyVersion.version_num))
        .outerjoin(SurveyVersion, col(SurveyVersion.survey_id) == Survey.id)
        .group_by(col(Survey.id))
    )
    if filters:
        count_stmt = count_stmt.where(*filters)
        stmt = stmt.where(*filters)
    rows, count = execute_page(
        session,
        count_stmt,
        stmt.order_by(col(Survey.created_at).desc()),
        offset=offset,
        limit=limit,
    )
    return templates.TemplateResponse(
        request,
        "list.html",
        list_context(
            request=request,
            user=user,
            title="Анкеты",
            columns=[
                {"key": "id", "label": "Идентификатор"},
                {"key": "name", "label": "Название"},
                {"key": "version", "label": "Версия"},
                {"key": "description", "label": "Описание"},
                {"key": "for_expert", "label": "В разметку"},
            ],
            rows=[
                {
                    "href": f"/surveys/{survey.id}",
                    "cells": {
                        "id": cell(survey.id),
                        "name": cell(survey.name),
                        "version": cell(version_num),
                        "description": cell(survey.description),
                        "for_expert": "да" if survey.for_expert else "нет",
                    },
                }
                for survey, version_num in rows
            ],
            count=count,
            page=page,
            filters=[
                {"name": "name", "label": "Название", "value": name},
                {"name": "description", "label": "Описание", "value": description},
            ],
            filter_values={"name": name, "description": description},
        ),
    )


def _display_num_text(value: int) -> str:
    return str(value)


def _active_sort(sort: str) -> str:
    if sort in {"order", "-order", "display", "-display"}:
        return sort
    return "display"


def _sort_questions(
    questions: list[dict[str, str | int]], sort: str
) -> list[dict[str, str | int]]:
    active = _active_sort(sort)

    def key(item: dict[str, str | int]) -> tuple[int, int, int, str]:
        order = int(item["order_number"])
        try:
            display = int(item["display_num"])
        except TypeError, ValueError:
            display = 10**9
        question_id = str(item["question_id"])
        if active == "order":
            return (order, display, 0, question_id)
        if active == "-order":
            return (-order, display, 0, question_id)
        placed = 1 if active == "-display" else 0
        number = -display if active == "-display" else display
        return (placed, number, order, question_id)

    return sorted(questions, key=key)


def _sort_header(title: str, column: str, sort: str) -> dict[str, str]:
    active = _active_sort(sort)
    if active == column:
        label = f"{title} ↑"
        target = f"-{column}"
    elif active == f"-{column}":
        label = f"{title} ↓"
        target = column
    else:
        label = title
        target = column
    return {"label": label, "href": f"?sort={target}"}


def _question_fields(
    rows: list[tuple[Question, Scale, SurveyQuestion]],
) -> list[dict[str, str | int]]:
    return [
        {
            "question_id": str(link.question_id),
            "order_number": link.order_num,
            "display_num": _display_num_text(link.display_num),
            "group": link.group,
            "text": question.text,
            "scale_name": scale.name,
        }
        for question, scale, link in rows
    ]


def _survey_detail_response(
    request: Request,
    session: SessionDep,
    user: User,
    survey_id: uuid.UUID,
    *,
    error: str | None = None,
    status_code: int = 200,
    questions: list[dict[str, str | int]] | None = None,
    sort: str = "",
) -> Any:
    try:
        survey = catalog.get_survey(session, survey_id)
        version = catalog.get_latest_survey_version(session, survey_id)
        rows = catalog.get_version_questions(session, version.id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return templates.TemplateResponse(
        request,
        "survey_detail.html",
        {
            "user": user,
            "survey": survey,
            "version": version,
            "can_edit": has_permission(request, Permission.SURVEYS_EDIT),
            "error": error,
            "questions": _sort_questions(
                questions if questions is not None else _question_fields(rows),
                sort,
            ),
            "sort": _active_sort(sort),
            "order_sort": _sort_header("Порядок", "order", sort),
            "display_sort": _sort_header("Номер", "display", sort),
        },
        status_code=status_code,
    )


def _parse_display_num(raw: str) -> int:
    text = raw.strip()
    if not text:
        raise catalog.CatalogUpdateError("Отображаемый номер обязателен")
    try:
        return int(text)
    except ValueError as exc:
        raise catalog.CatalogUpdateError(
            "Отображаемый номер должен быть целым"
        ) from exc


@router.get("/surveys/{survey_id}")
def survey_detail(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SURVEYS_VIEW)],
    survey_id: uuid.UUID,
    sort: str = "",
) -> Any:
    return _survey_detail_response(request, session, user, survey_id, sort=sort)


@router.post("/surveys/{survey_id}")
def survey_questions_update(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SURVEYS_EDIT)],
    survey_id: uuid.UUID,
    question_id: list[str] = Form(default=[]),
    display_num: list[str] = Form(default=[]),
    group: list[str] = Form(default=[]),
    sort: str = Form(""),
) -> Any:
    try:
        version = catalog.get_latest_survey_version(session, survey_id)
        rows = catalog.get_version_questions(session, version.id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    posted = _question_fields(rows)
    by_id = {item["question_id"]: item for item in posted}
    if (
        len(question_id) != len(display_num)
        or len(question_id) != len(group)
        or len(question_id) != len(posted)
    ):
        return _survey_detail_response(
            request,
            session,
            user,
            survey_id,
            error="Некорректные данные вопросов",
            status_code=400,
            sort=sort,
        )
    for raw_id, raw_display, raw_group in zip(
        question_id, display_num, group, strict=True
    ):
        item = by_id.get(raw_id)
        if item is None:
            return _survey_detail_response(
                request,
                session,
                user,
                survey_id,
                error="Некорректные данные вопросов",
                status_code=400,
                sort=sort,
            )
        item["display_num"] = raw_display
        item["group"] = raw_group
    try:
        updates = [
            (
                uuid.UUID(str(item["question_id"])),
                _parse_display_num(str(item["display_num"])),
                str(item["group"]).strip(),
            )
            for item in posted
        ]
        if any(not group_value for _question, _display, group_value in updates):
            raise catalog.CatalogUpdateError("Группа обязательна")
        catalog.update_survey_question_layout(session, version.id, updates)
    except catalog.CatalogUpdateError as exc:
        session.rollback()
        return _survey_detail_response(
            request,
            session,
            user,
            survey_id,
            error=str(exc),
            status_code=400,
            questions=posted,
            sort=sort,
        )
    except ValueError as exc:
        session.rollback()
        return _survey_detail_response(
            request,
            session,
            user,
            survey_id,
            error=str(exc),
            status_code=400,
            questions=posted,
            sort=sort,
        )
    target = f"/surveys/{survey_id}"
    if _active_sort(sort) != "display":
        target = f"{target}?sort={_active_sort(sort)}"
    return RedirectResponse(target, status_code=303)


def _parse_for_expert(raw: str) -> bool:
    value = raw.strip().lower()
    if value in {"true", "1", "yes", "да"}:
        return True
    if value in {"false", "0", "no", "нет"}:
        return False
    raise catalog.CatalogUpdateError("Поле «В разметку» должно быть да или нет")


@router.post("/surveys/{survey_id}/for-expert")
def survey_for_expert_update(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.SURVEYS_EDIT)],
    survey_id: uuid.UUID,
    for_expert: str = Form(""),
) -> Any:
    try:
        catalog.update_survey_for_expert(
            session, survey_id, _parse_for_expert(for_expert)
        )
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except catalog.CatalogUpdateError as exc:
        session.rollback()
        return _survey_detail_response(
            request,
            session,
            user,
            survey_id,
            error=str(exc),
            status_code=400,
        )
    return RedirectResponse(f"/surveys/{survey_id}", status_code=303)
