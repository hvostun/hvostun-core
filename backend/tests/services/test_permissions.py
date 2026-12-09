from sqlmodel import Session, select

from app import crud
from app.models import RolePermission, User, UserCreate, UserGroup
from app.services.permissions import (
    ALL_PERMISSIONS,
    CONFIGURABLE_ROLES,
    DEFAULT_ROLE_PERMISSIONS,
    Permission,
    effective_permissions,
    reset_permission_matrix,
    role_effective_permissions,
    save_permission_matrix,
    sync_default_role_permissions,
)
from tests.utils.utils import random_lower_string


def _user(db: Session, group: UserGroup, *, superuser: bool = False) -> User:
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"perm-{random_lower_string()}@example.com",
            password=f"Perm1-{random_lower_string()[:8]}",
            group=group,
        ),
    )
    if superuser:
        user.is_superuser = True
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def test_empty_table_uses_defaults_including_dogs_view(db: Session) -> None:
    reset_permission_matrix(db)
    for role in CONFIGURABLE_ROLES:
        assert role_effective_permissions(db, role) == DEFAULT_ROLE_PERMISSIONS[role]
        assert Permission.DOGS_VIEW in DEFAULT_ROLE_PERMISSIONS[role]


def test_superuser_keeps_all_permissions_when_role_is_denied(db: Session) -> None:
    reset_permission_matrix(db)
    user = _user(db, UserGroup.ADMIN, superuser=True)
    try:
        save_permission_matrix(
            db,
            {role: set() for role in CONFIGURABLE_ROLES},
            updated_by=user,
        )
        assert effective_permissions(db, user) == ALL_PERMISSIONS
    finally:
        reset_permission_matrix(db)


def test_save_and_reset_permission_matrix(db: Session) -> None:
    reset_permission_matrix(db)
    user = _user(db, UserGroup.ADMIN)
    try:
        enabled = {
            role: set(DEFAULT_ROLE_PERMISSIONS[role]) for role in CONFIGURABLE_ROLES
        }
        enabled[UserGroup.EXPERT].add(Permission.SURVEYS_VIEW)
        save_permission_matrix(db, enabled, updated_by=user)
        expert = _user(db, UserGroup.EXPERT)
        assert Permission.SURVEYS_VIEW in effective_permissions(db, expert)
        reset_permission_matrix(db)
        assert Permission.SURVEYS_VIEW not in role_effective_permissions(
            db, UserGroup.EXPERT
        )
    finally:
        reset_permission_matrix(db)


def test_sync_default_role_permissions_is_idempotent(db: Session) -> None:
    reset_permission_matrix(db)
    try:
        first = sync_default_role_permissions(db)
        assert first.unknown_groups == []
        assert first.inserted == 4 * len(Permission)
        assert first.updated == 0
        assert db.exec(select(RolePermission)).all()
        second = sync_default_role_permissions(db)
        assert second.inserted == 0
        assert second.updated == 0
        assert second.skipped == 4 * len(Permission)
        rows = {
            (row.role, row.permission): row
            for row in db.exec(select(RolePermission)).all()
        }
        manual = rows[(UserGroup.EXPERT, Permission.SURVEYS_VIEW.value)]
        manual.allowed = True
        db.add(manual)
        db.commit()
        third = sync_default_role_permissions(db)
        assert third.inserted == 0
        assert third.updated == 0
        db.refresh(manual)
        assert manual.allowed is True
        preview = sync_default_role_permissions(db, dry_run=True, force=True)
        assert preview.updated == 1
        db.refresh(manual)
        assert manual.allowed is True
        forced = sync_default_role_permissions(db, force=True)
        assert forced.updated == 1
        db.refresh(manual)
        assert manual.allowed is False
    finally:
        reset_permission_matrix(db)
