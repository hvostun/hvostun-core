import uuid
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlmodel import col, func, select

from app.admin.deps import (
    SessionDep,
    has_permission,
    require_any_permission,
    require_permission,
)
from app.admin.templating import PAGE_SIZE, cell, list_context, templates
from app.models import (
    Owner,
    Recommendation,
    RecommendationStatus,
    User,
    UserGroup,
)
from app.models.recommendation import RECOMMENDATION_STATUS_LABELS
from app.pagination import execute_page, page_window
from app.services import catalog
from app.services import dictionaries as dictionary_service
from app.services import users as user_service
from app.services.permissions import Permission

router = APIRouter()


def _render_list(
    *,
    request: Request,
    session: SessionDep,
    user: User,
    page: int,
    title: str,
    model: type[Any],
    statement: Any,
    filters_sql: list[Any],
    columns: list[dict[str, str]],
    row_cells: Any,
    filters: list[Any],
    filter_values: dict[str, str],
    row_href: Callable[[Any], str | None] | None = None,
    row_class: Callable[[Any], str] | None = None,
    create_href: str | None = None,
    create_label: str | None = None,
    link_key: str | None = None,
) -> Any:
    offset, limit, page = page_window(page, PAGE_SIZE)
    count_stmt = select(func.count()).select_from(model)
    if filters_sql:
        count_stmt = count_stmt.where(*filters_sql)
        statement = statement.where(*filters_sql)
    rows, count = execute_page(
        session,
        count_stmt,
        statement,
        offset=offset,
        limit=limit,
    )
    return templates.TemplateResponse(
        request,
        "list.html",
        list_context(
            request=request,
            user=user,
            title=title,
            columns=columns,
            rows=[
                {
                    "href": row_href(row) if row_href else None,
                    "class": row_class(row) if row_class else "",
                    "cells": row_cells(row),
                }
                for row in rows
            ],
            count=count,
            page=page,
            filters=filters,
            filter_values=filter_values,
            create_href=create_href,
            create_label=create_label,
            link_key=link_key,
        ),
    )


@router.get("/owners")
def owners_page(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.OWNERS_VIEW)],
    page: int = 1,
    name: str = "",
    email: str = "",
    phone: str = "",
) -> Any:
    filters_sql: list[Any] = []
    if name:
        filters_sql.append(col(Owner.name).ilike(f"%{name}%"))
    if email:
        filters_sql.append(col(Owner.email).ilike(f"%{email}%"))
    if phone:
        filters_sql.append(col(Owner.phone).ilike(f"%{phone}%"))
    return _render_list(
        request=request,
        session=session,
        user=user,
        page=page,
        title="Владельцы",
        model=Owner,
        statement=select(Owner).order_by(col(Owner.created_at).desc()),
        filters_sql=filters_sql,
        columns=[
            {"key": "id", "label": "Идентификатор"},
            {"key": "name", "label": "Имя"},
            {"key": "email", "label": "Эл. почта"},
            {"key": "phone", "label": "Телефон"},
            {"key": "contact", "label": "Контакт"},
        ],
        row_cells=lambda row: {
            "id": cell(row.id),
            "name": cell(row.name),
            "email": cell(row.email),
            "phone": cell(row.phone),
            "contact": cell(row.contact),
        },
        filters=[
            {"name": "name", "label": "Имя", "value": name},
            {"name": "email", "label": "Эл. почта", "value": email},
            {"name": "phone", "label": "Телефон", "value": phone},
        ],
        filter_values={"name": name, "email": email, "phone": phone},
    )


@router.get("/recommendations")
def recommendations_page(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.RECOMMENDATIONS_VIEW)],
    page: int = 1,
    status: str = "",
    group: str = "",
) -> Any:
    filters_sql: list[Any] = []
    can_edit_full = has_permission(request, Permission.RECOMMENDATIONS_EDIT)
    can_moderate = has_permission(request, Permission.RECOMMENDATIONS_MODERATE)
    show_status = (
        can_edit_full
        or can_moderate
        or has_permission(request, Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES)
    )
    visible_statuses = (
        RecommendationStatus.DRAFT,
        RecommendationStatus.ACTIVE,
        RecommendationStatus.CANCELED,
    )
    chosen = status if status in {item.value for item in visible_statuses} else ""
    categories = dictionary_service.recommendation_category_options(session)
    category_labels = {item["value"]: item["label"] for item in categories}
    chosen_group = group if group in category_labels else ""
    if not show_status:
        filters_sql.append(Recommendation.status == RecommendationStatus.ACTIVE)
    elif chosen:
        filters_sql.append(Recommendation.status == RecommendationStatus(chosen))
    if chosen_group:
        filters_sql.append(Recommendation.group == chosen_group)
    columns: list[dict[str, str]] = [
        {"key": "group", "label": "Категория"},
        {"key": "name", "label": "Название"},
        {"key": "description", "label": "Описание"},
    ]
    if show_status:
        columns.append({"key": "status", "label": "Статус"})
    category_filter: dict[str, Any] = {
        "name": "group",
        "type": "select",
        "label": "Категория",
        "value": chosen_group,
        "options": [{"value": "", "label": "Все"}, *categories],
    }
    status_filter: dict[str, Any] = {
        "name": "status",
        "type": "select",
        "label": "Статус",
        "value": chosen,
        "options": [
            {"value": "", "label": "Все"},
            *[
                {
                    "value": item.value,
                    "label": RECOMMENDATION_STATUS_LABELS[item],
                }
                for item in visible_statuses
            ],
        ],
    }
    return _render_list(
        request=request,
        session=session,
        user=user,
        page=page,
        title="Рекомендации",
        model=Recommendation,
        statement=select(Recommendation).order_by(
            col(Recommendation.name), col(Recommendation.created_at)
        ),
        filters_sql=filters_sql,
        columns=columns,
        row_cells=lambda row: {
            "group": cell(category_labels.get(row.group, row.group)),
            "name": cell(row.name),
            "description": cell(row.description),
            "status": cell(RECOMMENDATION_STATUS_LABELS[row.status]),
        },
        row_class=lambda row: (
            "recommendation-pending" if row.status == RecommendationStatus.DRAFT else ""
        ),
        filters=[category_filter, *([status_filter] if show_status else [])],
        filter_values={"group": chosen_group, "status": chosen},
        row_href=lambda row: f"/recommendations/{row.id}",
        create_href=(
            "/recommendations/new"
            if has_permission(request, Permission.RECOMMENDATIONS_CREATE)
            else None
        ),
        create_label="Создать",
        link_key="name",
    )


def _recommendation_form(
    *,
    name: str = "",
    slug: str = "",
    text: str = "",
    description: str = "",
    group: str = "",
    status: str = "",
) -> dict[str, str]:
    return {
        "name": name,
        "slug": slug,
        "text": text,
        "description": description,
        "group": group,
        "status": status,
    }


def _recommendation_form_from_row(row: Recommendation) -> dict[str, str]:
    return _recommendation_form(
        name=row.name,
        slug=row.slug,
        text=row.text,
        description=row.description or "",
        group=row.group,
        status=RecommendationStatus(row.status).value,
    )


def _recommendation_edit_mode(request: Request, target: Recommendation | None) -> str:
    if target is None:
        return "create"
    if has_permission(request, Permission.RECOMMENDATIONS_EDIT):
        return "full"
    if has_permission(request, Permission.RECOMMENDATIONS_MODERATE):
        return "moderate"
    return "view"


def _recommendation_form_response(
    request: Request,
    session: SessionDep,
    user: User,
    *,
    form: dict[str, str],
    target: Recommendation | None = None,
    error: str | None = None,
    status_code: int = 200,
    can_edit: bool | None = None,
) -> Any:
    return templates.TemplateResponse(
        request,
        "recommendation_form.html",
        {
            "user": user,
            "target": target,
            "form": form,
            "groups": dictionary_service.recommendation_category_options(
                session,
                current=None if target is None else target.group,
            ),
            "statuses": [
                {"value": item.value, "label": RECOMMENDATION_STATUS_LABELS[item]}
                for item in RecommendationStatus
            ],
            "error": error,
            "is_create": target is None,
            "edit_mode": _recommendation_edit_mode(request, target),
            "can_edit": (
                (
                    has_permission(request, Permission.RECOMMENDATIONS_EDIT)
                    or has_permission(request, Permission.RECOMMENDATIONS_MODERATE)
                )
                if can_edit is None
                else can_edit
            ),
        },
        status_code=status_code,
    )


def _recommendation_fields(
    name: str,
    slug: str,
    text: str,
    description: str,
    group: str,
    status: str = "",
) -> tuple[dict[str, str], str | None]:
    form = _recommendation_form(
        name=name,
        slug=slug,
        text=text,
        description=description,
        group=group,
        status=status,
    )
    if not name.strip() or not slug.strip() or not text.strip():
        return form, "Название, код и текст обязательны"
    return form, None


def _parse_recommendation_status(raw: str) -> RecommendationStatus | None:
    try:
        return RecommendationStatus(raw)
    except ValueError:
        return None


def _accepted_category(
    session: SessionDep, raw: str, *, current: str | None = None
) -> str | None:
    text = raw.strip()
    if not text:
        stored = "" if current is None else current.strip()
        return stored or None
    allowed = {
        item["value"]
        for item in dictionary_service.recommendation_category_options(session)
    }
    if current and current.strip():
        allowed.add(current.strip())
    return text if text in allowed else None


def _create_status(request: Request, raw: str) -> RecommendationStatus | None:
    if not (
        has_permission(request, Permission.RECOMMENDATIONS_MODERATE)
        and not has_permission(request, Permission.RECOMMENDATIONS_EDIT)
    ):
        return RecommendationStatus.DRAFT
    if not raw.strip():
        return RecommendationStatus.DRAFT
    return _parse_recommendation_status(raw)


@router.get("/recommendations/new")
def recommendation_new(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.RECOMMENDATIONS_CREATE)],
) -> Any:
    options = dictionary_service.recommendation_category_options(session)
    return _recommendation_form_response(
        request,
        session,
        user,
        form=_recommendation_form(
            group=options[0]["value"] if options else "",
            status=RecommendationStatus.DRAFT.value,
        ),
    )


@router.post("/recommendations/new")
def recommendation_create(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.RECOMMENDATIONS_CREATE)],
    name: str = Form(""),
    description: str = Form(""),
    group: str = Form(""),
    status: str = Form(""),
) -> Any:
    chosen = _create_status(request, status)
    form = _recommendation_form(
        name=name,
        description=description,
        group=group.strip(),
        status=(chosen or RecommendationStatus.DRAFT).value,
    )
    if chosen is None:
        return _recommendation_form_response(
            request,
            session,
            user,
            form=form,
            error="Неизвестный статус",
            status_code=400,
        )
    if not name.strip() or not description.strip():
        return _recommendation_form_response(
            request,
            session,
            user,
            form=form,
            error="Название и описание обязательны",
            status_code=400,
        )
    chosen_group = _accepted_category(session, group)
    if chosen_group is None:
        return _recommendation_form_response(
            request,
            session,
            user,
            form=form,
            error="Неизвестная категория",
            status_code=400,
        )
    try:
        created = catalog.create_recommendation(
            session,
            name=name.strip(),
            slug=catalog.unique_recommendation_slug(session, name),
            text="",
            description=description.strip(),
            group=chosen_group,
            status=chosen,
        )
    except (catalog.CatalogUpdateError, ValueError) as exc:
        return _recommendation_form_response(
            request, session, user, form=form, error=str(exc), status_code=400
        )
    return RedirectResponse(f"/recommendations/{created.id}", status_code=303)


@router.get("/recommendations/{recommendation_id}")
def recommendation_detail(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.RECOMMENDATIONS_VIEW)],
    recommendation_id: uuid.UUID,
) -> Any:
    try:
        target = catalog.get_recommendation(session, recommendation_id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    show_status = (
        has_permission(request, Permission.RECOMMENDATIONS_EDIT)
        or has_permission(request, Permission.RECOMMENDATIONS_MODERATE)
        or has_permission(request, Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES)
    )
    if not show_status and target.status not in (
        RecommendationStatus.ACTIVE,
        RecommendationStatus.DRAFT,
    ):
        raise HTTPException(status_code=404, detail="Recommendation not found")
    return _recommendation_form_response(
        request,
        session,
        user,
        form=_recommendation_form_from_row(target),
        target=target,
    )


@router.post("/recommendations/{recommendation_id}")
def recommendation_update(
    request: Request,
    session: SessionDep,
    user: Annotated[
        User,
        require_any_permission(
            Permission.RECOMMENDATIONS_EDIT,
            Permission.RECOMMENDATIONS_MODERATE,
        ),
    ],
    recommendation_id: uuid.UUID,
    name: str = Form(""),
    slug: str = Form(""),
    text: str = Form(""),
    description: str = Form(""),
    group: str = Form(""),
    status: str = Form(""),
) -> Any:
    try:
        target = catalog.get_recommendation(session, recommendation_id)
    except catalog.CatalogNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    moderate = has_permission(
        request, Permission.RECOMMENDATIONS_MODERATE
    ) and not has_permission(request, Permission.RECOMMENDATIONS_EDIT)
    if moderate:
        form = _recommendation_form_from_row(target)
        form["description"] = description
        form["group"] = group
        form["status"] = status
        parsed_status = _parse_recommendation_status(status)
        if parsed_status is None:
            return _recommendation_form_response(
                request,
                session,
                user,
                form=form,
                target=target,
                error="Неизвестный статус",
                status_code=400,
            )
        saved_name = target.name
        saved_slug = target.slug
        saved_text = target.text
        saved_description = description.strip() or None
        chosen_group = _accepted_category(session, group, current=target.group)
        if chosen_group is None:
            return _recommendation_form_response(
                request,
                session,
                user,
                form=form,
                target=target,
                error="Неизвестная категория",
                status_code=400,
            )
        saved_group = chosen_group
    else:
        form, error = _recommendation_fields(
            name, slug, text, description, group, status
        )
        if error:
            return _recommendation_form_response(
                request,
                session,
                user,
                form=form,
                target=target,
                error=error,
                status_code=400,
            )
        parsed_status = (
            RecommendationStatus(target.status)
            if not status.strip()
            else _parse_recommendation_status(status)
        )
        if parsed_status is None:
            return _recommendation_form_response(
                request,
                session,
                user,
                form=form,
                target=target,
                error="Неизвестный статус",
                status_code=400,
            )
        saved_name = name.strip()
        saved_slug = slug.strip()
        saved_text = text.strip()
        saved_description = description.strip() or None
        chosen_group = _accepted_category(session, group, current=target.group)
        if chosen_group is None:
            return _recommendation_form_response(
                request,
                session,
                user,
                form=form,
                target=target,
                error="Неизвестная категория",
                status_code=400,
            )
        saved_group = chosen_group
    try:
        catalog.update_recommendation(
            session,
            recommendation_id,
            name=saved_name,
            slug=saved_slug,
            text=saved_text,
            description=saved_description,
            group=saved_group,
            status=parsed_status,
            text_and_status_only=moderate,
        )
    except (catalog.CatalogUpdateError, ValueError) as exc:
        session.rollback()
        return _recommendation_form_response(
            request,
            session,
            user,
            form=form,
            target=target,
            error=str(exc),
            status_code=400,
        )
    return RedirectResponse(f"/recommendations/{recommendation_id}", status_code=303)


@router.get("/users")
def users_page(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.USERS_VIEW)],
    page: int = 1,
    email: str = "",
    full_name: str = "",
) -> Any:
    filters_sql: list[Any] = []
    if email:
        filters_sql.append(col(User.email).ilike(f"%{email}%"))
    if full_name:
        filters_sql.append(col(User.full_name).ilike(f"%{full_name}%"))
    return _render_list(
        request=request,
        session=session,
        user=user,
        page=page,
        title="Администраторы",
        model=User,
        statement=select(User).order_by(col(User.created_at).desc()),
        filters_sql=filters_sql,
        columns=[
            {"key": "email", "label": "Эл. почта"},
            {"key": "full_name", "label": "Имя"},
            {"key": "group", "label": "Группа"},
            {"key": "is_superuser", "label": "Суперпользователь", "type": "checkbox"},
            {"key": "is_active", "label": "Активен", "type": "checkbox"},
        ],
        row_cells=lambda row: {
            "email": cell(row.email),
            "full_name": cell(row.full_name),
            "group": cell(row.group),
            "is_superuser": row.is_superuser,
            "is_active": row.is_active,
        },
        filters=[
            {"name": "email", "label": "Эл. почта", "value": email},
            {
                "name": "full_name",
                "label": "Имя",
                "value": full_name,
            },
        ],
        filter_values={"email": email, "full_name": full_name},
        row_href=lambda row: f"/users/{row.id}",
        create_href=(
            "/users/new" if has_permission(request, Permission.USERS_EDIT) else None
        ),
        create_label="Создать администратора",
    )


def _user_form(
    *,
    email: str = "",
    full_name: str = "",
    group: str = UserGroup.EXPERT,
    phone: str = "",
    contact: str = "",
    is_active: str = "true",
    is_superuser: str = "false",
    password: str = "",
) -> dict[str, str]:
    return {
        "email": email,
        "full_name": full_name,
        "group": group,
        "phone": phone,
        "contact": contact,
        "is_active": is_active,
        "is_superuser": is_superuser,
        "password": password,
    }


def _user_form_from_row(row: User) -> dict[str, str]:
    return _user_form(
        email=row.email,
        full_name=row.full_name or "",
        group=row.group,
        phone=row.phone or "",
        contact=row.contact or "",
        is_active="true" if row.is_active else "false",
        is_superuser="true" if row.is_superuser else "false",
    )


def _user_form_response(
    request: Request,
    user: User,
    *,
    form: dict[str, str],
    target: User | None = None,
    error: str | None = None,
    status_code: int = 200,
) -> Any:
    return templates.TemplateResponse(
        request,
        "user_form.html",
        {
            "user": user,
            "target": target,
            "form": form,
            "groups": [item.value for item in UserGroup],
            "error": error,
            "is_create": target is None,
            "can_edit": has_permission(request, Permission.USERS_EDIT),
            "can_manage_superusers": user.is_superuser,
        },
        status_code=status_code,
    )


@router.get("/users/new")
def user_new(
    request: Request,
    user: Annotated[User, require_permission(Permission.USERS_EDIT)],
) -> Any:
    return _user_form_response(request, user, form=_user_form())


@router.post("/users/new")
def user_create(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.USERS_EDIT)],
    email: str = Form(""),
    password: str = Form(""),
    full_name: str = Form(""),
    group: str = Form(UserGroup.EXPERT),
    phone: str = Form(""),
    contact: str = Form(""),
    is_active: str = Form("true"),
    is_superuser: str = Form("false"),
) -> Any:
    form = _user_form(
        email=email,
        full_name=full_name,
        group=group,
        phone=phone,
        contact=contact,
        is_active=is_active,
        is_superuser=is_superuser,
        password=password,
    )
    if not user.is_superuser and is_superuser == "true":
        return _user_form_response(
            request,
            user,
            form=form,
            error="Только суперпользователь может назначать флаг суперпользователя",
            status_code=403,
        )
    try:
        created = user_service.create_admin_user(
            session,
            email=email,
            password=password,
            full_name=full_name,
            group=group,
            phone=phone,
            contact=contact,
            is_active=is_active,
            is_superuser=is_superuser,
        )
    except user_service.UserFormError as exc:
        return _user_form_response(
            request, user, form=form, error=str(exc), status_code=400
        )
    return RedirectResponse(f"/users/{created.id}", status_code=303)


@router.get("/users/{user_id}")
def user_detail(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.USERS_VIEW)],
    user_id: uuid.UUID,
) -> Any:
    try:
        target = user_service.get_user(session, user_id)
    except user_service.UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if target.is_superuser and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Forbidden")
    return _user_form_response(
        request, user, form=_user_form_from_row(target), target=target
    )


@router.post("/users/{user_id}")
def user_update(
    request: Request,
    session: SessionDep,
    user: Annotated[User, require_permission(Permission.USERS_EDIT)],
    user_id: uuid.UUID,
    email: str = Form(""),
    password: str = Form(""),
    full_name: str = Form(""),
    group: str = Form(UserGroup.EXPERT),
    phone: str = Form(""),
    contact: str = Form(""),
    is_active: str = Form("true"),
    is_superuser: str = Form("false"),
) -> Any:
    try:
        target = user_service.get_user(session, user_id)
    except user_service.UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if target.is_superuser and not user.is_superuser:
        raise HTTPException(status_code=403, detail="Forbidden")
    form = _user_form(
        email=email,
        full_name=full_name,
        group=group,
        phone=phone,
        contact=contact,
        is_active=is_active,
        is_superuser=is_superuser,
        password=password,
    )
    if not user.is_superuser and is_superuser == "true":
        return _user_form_response(
            request,
            user,
            form=form,
            target=target,
            error="Только суперпользователь может назначать флаг суперпользователя",
            status_code=403,
        )
    try:
        user_service.update_admin_user(
            session,
            user_id=user_id,
            current_user=user,
            email=email,
            password=password,
            full_name=full_name,
            group=group,
            phone=phone,
            contact=contact,
            is_active=is_active,
            is_superuser=is_superuser,
        )
    except user_service.UserFormError as exc:
        return _user_form_response(
            request,
            user,
            form=form,
            target=target,
            error=str(exc),
            status_code=400,
        )
    return RedirectResponse(f"/users/{user_id}", status_code=303)
