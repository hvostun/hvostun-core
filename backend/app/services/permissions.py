"""Role permission matrix for the admin UI.

Codes are ``section.action``. ``is_superuser`` always receives every code and is
not stored in ``role_permissions``. Editing someone else's session
recommendations is also not a matrix code: that stays ``user.is_superuser``.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from sqlmodel import Session, col, func, select

from app.models import RolePermission, User, UserGroup


class Permission(StrEnum):
    DOGS_VIEW = "dogs.view"
    DOGS_EDIT = "dogs.edit"
    DOGS_ASK_RAG = "dogs.ask_rag"
    SURVEYS_VIEW = "surveys.view"
    SURVEYS_EDIT = "surveys.edit"
    SCALES_VIEW = "scales.view"
    SCALES_EDIT = "scales.edit"
    SESSIONS_VIEW = "sessions.view"
    SESSIONS_RECOMMENDATIONS_EDIT = "sessions.recommendations_edit"
    SESSIONS_RECOMMENDATIONS_VIEW_ALL = "sessions.recommendations_view_all"
    SESSIONS_EVALUATION_COUNTS = "sessions.evaluation_counts"
    SESSIONS_GENERATE_SUMMARY = "sessions.generate_summary"
    RECOMMENDATIONS_VIEW = "recommendations.view"
    RECOMMENDATIONS_VIEW_ALL_STATUSES = "recommendations.view_all_statuses"
    RECOMMENDATIONS_CREATE = "recommendations.create"
    RECOMMENDATIONS_MODERATE = "recommendations.moderate"
    RECOMMENDATIONS_EDIT = "recommendations.edit"
    STATS_VIEW = "stats.view"
    STATS_PUBLISH_TELEGRAM = "stats.publish_telegram"
    USERS_VIEW = "users.view"
    USERS_EDIT = "users.edit"
    DICTIONARIES_VIEW = "dictionaries.view"
    DICTIONARIES_EDIT = "dictionaries.edit"
    OWNERS_VIEW = "owners.view"
    ANSWER_EVENTS_VIEW = "answer_events.view"


@dataclass(frozen=True)
class PermissionSpec:
    code: Permission
    section: str
    label: str


PERMISSION_SPECS: tuple[PermissionSpec, ...] = (
    PermissionSpec(Permission.DOGS_VIEW, "Собаки", "Просмотр списка и карточки"),
    PermissionSpec(Permission.DOGS_EDIT, "Собаки", "Редактирование карточки"),
    PermissionSpec(Permission.DOGS_ASK_RAG, "Собаки", "Вопрос к модели (RAG)"),
    PermissionSpec(Permission.SURVEYS_VIEW, "Анкеты", "Просмотр списка и вопросов"),
    PermissionSpec(
        Permission.SURVEYS_EDIT, "Анкеты", "Редактирование вопросов и групп"
    ),
    PermissionSpec(Permission.SCALES_VIEW, "Шкалы", "Просмотр списка и карточки"),
    PermissionSpec(Permission.SCALES_EDIT, "Шкалы", "Редактирование шкал"),
    PermissionSpec(
        Permission.SESSIONS_VIEW, "Ответы (сессии)", "Просмотр списка и карточки сессии"
    ),
    PermissionSpec(
        Permission.SESSIONS_RECOMMENDATIONS_EDIT,
        "Ответы (сессии)",
        "Добавлять, править и удалять свои назначения",
    ),
    PermissionSpec(
        Permission.SESSIONS_RECOMMENDATIONS_VIEW_ALL,
        "Ответы (сессии)",
        "Видеть назначения всех пользователей",
    ),
    PermissionSpec(
        Permission.SESSIONS_EVALUATION_COUNTS,
        "Ответы (сессии)",
        "Видеть колонки «Оценили» и «Кластер»",
    ),
    PermissionSpec(
        Permission.SESSIONS_GENERATE_SUMMARY,
        "Ответы (сессии)",
        "Генерировать сводку GigaChat",
    ),
    PermissionSpec(
        Permission.RECOMMENDATIONS_VIEW,
        "Рекомендации (каталог)",
        "Просмотр списка и карточки активных",
    ),
    PermissionSpec(
        Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES,
        "Рекомендации (каталог)",
        "Видеть черновики и отклонённые",
    ),
    PermissionSpec(
        Permission.RECOMMENDATIONS_CREATE,
        "Рекомендации (каталог)",
        "Создавать рекомендации в каталоге",
    ),
    PermissionSpec(
        Permission.RECOMMENDATIONS_MODERATE,
        "Рекомендации (каталог)",
        "Модерировать статус рекомендации",
    ),
    PermissionSpec(
        Permission.RECOMMENDATIONS_EDIT,
        "Рекомендации (каталог)",
        "Полное редактирование карточки каталога",
    ),
    PermissionSpec(Permission.STATS_VIEW, "Статистика", "Просмотр страницы статистики"),
    PermissionSpec(
        Permission.STATS_PUBLISH_TELEGRAM,
        "Статистика",
        "Публикация отчёта в Telegram",
    ),
    PermissionSpec(
        Permission.USERS_VIEW,
        "Пользователи",
        "Просмотр списка и карточек пользователей",
    ),
    PermissionSpec(
        Permission.USERS_EDIT, "Пользователи", "Создание и правка обычных пользователей"
    ),
    PermissionSpec(
        Permission.DICTIONARIES_VIEW, "Служебные разделы", "Просмотр справочников"
    ),
    PermissionSpec(
        Permission.DICTIONARIES_EDIT,
        "Служебные разделы",
        "Создание и правка справочников",
    ),
    PermissionSpec(
        Permission.OWNERS_VIEW, "Служебные разделы", "Просмотр списка владельцев"
    ),
    PermissionSpec(
        Permission.ANSWER_EVENTS_VIEW, "Служебные разделы", "Просмотр событий ответов"
    ),
)

ALL_PERMISSIONS: frozenset[Permission] = frozenset(Permission)

CONFIGURABLE_ROLES: tuple[UserGroup, ...] = (
    UserGroup.ADMIN,
    UserGroup.EXPERT,
    UserGroup.MODERATOR,
    UserGroup.AUDITOR,
)

ROLE_LABELS: dict[UserGroup, str] = {
    UserGroup.ADMIN: "Администратор",
    UserGroup.EXPERT: "Эксперт",
    UserGroup.MODERATOR: "Модератор",
    UserGroup.AUDITOR: "Аудитор",
}

_KNOWN_GROUPS = frozenset(item.value for item in UserGroup)


def _codes(*permissions: Permission) -> frozenset[Permission]:
    return frozenset(permissions)


DEFAULT_ROLE_PERMISSIONS: dict[UserGroup, frozenset[Permission]] = {
    UserGroup.ADMIN: _codes(
        Permission.DOGS_VIEW,
        Permission.DOGS_EDIT,
        Permission.DOGS_ASK_RAG,
        Permission.SURVEYS_VIEW,
        Permission.SURVEYS_EDIT,
        Permission.SCALES_VIEW,
        Permission.SCALES_EDIT,
        Permission.SESSIONS_VIEW,
        Permission.SESSIONS_RECOMMENDATIONS_EDIT,
        Permission.SESSIONS_RECOMMENDATIONS_VIEW_ALL,
        Permission.SESSIONS_EVALUATION_COUNTS,
        Permission.SESSIONS_GENERATE_SUMMARY,
        Permission.RECOMMENDATIONS_VIEW,
        Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES,
        Permission.RECOMMENDATIONS_CREATE,
        Permission.RECOMMENDATIONS_MODERATE,
        Permission.RECOMMENDATIONS_EDIT,
        Permission.STATS_VIEW,
        Permission.STATS_PUBLISH_TELEGRAM,
        Permission.USERS_VIEW,
        Permission.USERS_EDIT,
    ),
    UserGroup.EXPERT: _codes(
        Permission.DOGS_VIEW,
        Permission.DOGS_ASK_RAG,
        Permission.SESSIONS_VIEW,
        Permission.SESSIONS_RECOMMENDATIONS_EDIT,
        Permission.RECOMMENDATIONS_VIEW,
        Permission.RECOMMENDATIONS_CREATE,
    ),
    UserGroup.MODERATOR: _codes(
        Permission.DOGS_VIEW,
        Permission.DOGS_ASK_RAG,
        Permission.SESSIONS_VIEW,
        Permission.SESSIONS_RECOMMENDATIONS_EDIT,
        Permission.RECOMMENDATIONS_VIEW,
        Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES,
        Permission.RECOMMENDATIONS_CREATE,
        Permission.RECOMMENDATIONS_MODERATE,
        Permission.STATS_VIEW,
        Permission.STATS_PUBLISH_TELEGRAM,
    ),
    UserGroup.AUDITOR: _codes(
        Permission.DOGS_VIEW,
        Permission.SURVEYS_VIEW,
        Permission.SCALES_VIEW,
        Permission.SESSIONS_VIEW,
        Permission.SESSIONS_RECOMMENDATIONS_VIEW_ALL,
        Permission.SESSIONS_EVALUATION_COUNTS,
        Permission.RECOMMENDATIONS_VIEW,
        Permission.RECOMMENDATIONS_VIEW_ALL_STATUSES,
        Permission.STATS_VIEW,
        Permission.USERS_VIEW,
    ),
}


@dataclass(frozen=True)
class SyncResult:
    inserted: int
    updated: int
    skipped: int
    role_user_counts: dict[str, int]
    superuser_count: int
    unknown_groups: list[str]


def permissions_by_section() -> list[tuple[str, list[PermissionSpec]]]:
    sections: list[tuple[str, list[PermissionSpec]]] = []
    for spec in PERMISSION_SPECS:
        if not sections or sections[-1][0] != spec.section:
            sections.append((spec.section, []))
        sections[-1][1].append(spec)
    return sections


def _known_permission(code: str) -> Permission | None:
    try:
        return Permission(code)
    except ValueError:
        return None


def _apply_rows(
    base: dict[UserGroup, set[Permission]], rows: list[RolePermission]
) -> None:
    for row in rows:
        if row.role not in base:
            continue
        perm = _known_permission(row.permission)
        if perm is None:
            continue
        if row.allowed:
            base[row.role].add(perm)
        else:
            base[row.role].discard(perm)


def role_effective_permissions(
    session: Session, role: UserGroup
) -> frozenset[Permission]:
    allowed = set(DEFAULT_ROLE_PERMISSIONS[role])
    rows = list(
        session.exec(select(RolePermission).where(RolePermission.role == role)).all()
    )
    _apply_rows({role: allowed}, rows)
    return frozenset(allowed)


def effective_permissions(session: Session, user: User) -> frozenset[Permission]:
    if user.is_superuser:
        return ALL_PERMISSIONS
    return role_effective_permissions(session, user.group)


def has_permission(session: Session, user: User, permission: Permission) -> bool:
    return permission in effective_permissions(session, user)


def permission_matrix(session: Session) -> dict[UserGroup, frozenset[Permission]]:
    base = {role: set(DEFAULT_ROLE_PERMISSIONS[role]) for role in CONFIGURABLE_ROLES}
    rows = list(session.exec(select(RolePermission)).all())
    _apply_rows(base, rows)
    return {role: frozenset(perms) for role, perms in base.items()}


def save_permission_matrix(
    session: Session,
    enabled: Mapping[UserGroup, set[Permission]],
    *,
    updated_by: User | None,
) -> None:
    existing = {
        (row.role, row.permission): row
        for row in session.exec(select(RolePermission)).all()
    }
    actor_id = None if updated_by is None else updated_by.id
    for role in CONFIGURABLE_ROLES:
        enabled_for_role = enabled.get(role, set())
        for perm in Permission:
            allowed = perm in enabled_for_role
            row = existing.get((role, perm.value))
            if row is None:
                session.add(
                    RolePermission(
                        role=role,
                        permission=perm.value,
                        allowed=allowed,
                        updated_by=actor_id,
                    )
                )
            else:
                row.allowed = allowed
                row.updated_by = actor_id
                session.add(row)
    session.commit()


def reset_permission_matrix(session: Session) -> None:
    for row in session.exec(select(RolePermission)).all():
        session.delete(row)
    session.commit()


def _user_group_stats(session: Session) -> tuple[dict[str, int], int, list[str]]:
    counts: dict[str, int] = {}
    superuser_count = 0
    unknown: list[str] = []
    rows = session.exec(
        select(col(User.group), col(User.is_superuser), func.count())
        .group_by(col(User.group), col(User.is_superuser))
        .order_by(col(User.group))
    ).all()
    for group, is_superuser, count in rows:
        name = "" if group is None else str(group)
        counts[name] = counts.get(name, 0) + int(count)
        if is_superuser:
            superuser_count += int(count)
        if name not in _KNOWN_GROUPS and name not in unknown:
            unknown.append(name)
    return counts, superuser_count, unknown


def sync_default_role_permissions(
    session: Session,
    *,
    force: bool = False,
    updated_by: User | None = None,
    dry_run: bool = False,
) -> SyncResult:
    role_user_counts, superuser_count, unknown_groups = _user_group_stats(session)
    if unknown_groups:
        return SyncResult(
            inserted=0,
            updated=0,
            skipped=0,
            role_user_counts=role_user_counts,
            superuser_count=superuser_count,
            unknown_groups=unknown_groups,
        )
    existing = {
        (row.role, row.permission): row
        for row in session.exec(select(RolePermission)).all()
    }
    actor_id: uuid.UUID | None = None if updated_by is None else updated_by.id
    inserted = 0
    updated = 0
    skipped = 0
    for role in CONFIGURABLE_ROLES:
        defaults = DEFAULT_ROLE_PERMISSIONS[role]
        for perm in Permission:
            desired = perm in defaults
            row = existing.get((role, perm.value))
            if row is None:
                inserted += 1
                if not dry_run:
                    session.add(
                        RolePermission(
                            role=role,
                            permission=perm.value,
                            allowed=desired,
                            updated_by=actor_id,
                        )
                    )
                continue
            if not force or row.allowed == desired:
                skipped += 1
                continue
            updated += 1
            if not dry_run:
                row.allowed = desired
                row.updated_by = actor_id
                session.add(row)
    if not dry_run:
        session.commit()
    return SyncResult(
        inserted=inserted,
        updated=updated,
        skipped=skipped,
        role_user_counts=role_user_counts,
        superuser_count=superuser_count,
        unknown_groups=[],
    )
