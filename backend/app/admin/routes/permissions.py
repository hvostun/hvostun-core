from typing import Any

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.admin.deps import SessionDep, SuperUser
from app.admin.templating import templates
from app.models import UserGroup
from app.services import permissions as permissions_service
from app.services.permissions import Permission

router = APIRouter()

_BAD_MATRIX = "Некорректные данные прав"


def _enabled_from_form(values: list[str]) -> dict[UserGroup, set[Permission]]:
    enabled: dict[UserGroup, set[Permission]] = {
        role: set() for role in permissions_service.CONFIGURABLE_ROLES
    }
    for raw in values:
        role_raw, separator, perm_raw = raw.partition(":")
        if not separator or not role_raw or not perm_raw:
            raise ValueError(_BAD_MATRIX)
        try:
            role = UserGroup(role_raw)
            perm = Permission(perm_raw)
        except ValueError as exc:
            raise ValueError(_BAD_MATRIX) from exc
        if role not in enabled:
            raise ValueError(_BAD_MATRIX)
        enabled[role].add(perm)
    return enabled


@router.get("/permissions")
def permissions_page(
    request: Request,
    session: SessionDep,
    user: SuperUser,
    saved: str = "",
    reset: str = "",
) -> Any:
    notice = None
    if saved:
        notice = "Права сохранены"
    elif reset:
        notice = "Права сброшены к значениям по умолчанию"
    return templates.TemplateResponse(
        request,
        "permissions.html",
        {
            "user": user,
            "sections": permissions_service.permissions_by_section(),
            "matrix": permissions_service.permission_matrix(session),
            "roles": permissions_service.CONFIGURABLE_ROLES,
            "role_labels": permissions_service.ROLE_LABELS,
            "notice": notice,
        },
    )


@router.post("/permissions")
def permissions_save(
    session: SessionDep,
    user: SuperUser,
    perm: list[str] = Form(default=[]),
) -> Any:
    try:
        enabled = _enabled_from_form(perm)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    permissions_service.save_permission_matrix(session, enabled, updated_by=user)
    return RedirectResponse("/permissions?saved=1", status_code=303)


@router.post("/permissions/reset")
def permissions_reset(session: SessionDep, _user: SuperUser) -> RedirectResponse:
    permissions_service.reset_permission_matrix(session)
    return RedirectResponse("/permissions?reset=1", status_code=303)
