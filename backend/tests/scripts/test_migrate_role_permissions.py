from sqlmodel import Session, func, select

from app import crud
from app.models import RolePermission, UserCreate, UserGroup
from app.services.permissions import Permission, reset_permission_matrix
from scripts.migrate_role_permissions import main
from tests.utils.utils import random_lower_string


def test_migrate_dry_run_does_not_write(db: Session) -> None:
    reset_permission_matrix(db)
    try:
        crud.create_user(
            session=db,
            user_create=UserCreate(
                email=f"migrate-{random_lower_string()}@example.com",
                password=f"Mig1-{random_lower_string()[:8]}",
                group=UserGroup.EXPERT,
            ),
        )
        assert main(["--dry-run"]) == 0
        db.expire_all()
        assert db.exec(select(func.count()).select_from(RolePermission)).one() == 0
    finally:
        reset_permission_matrix(db)


def test_migrate_is_idempotent(db: Session) -> None:
    reset_permission_matrix(db)
    try:
        assert main([]) == 0
        db.expire_all()
        first = db.exec(select(func.count()).select_from(RolePermission)).one()
        assert first == 4 * len(Permission)
        assert main([]) == 0
        db.expire_all()
        assert db.exec(select(func.count()).select_from(RolePermission)).one() == first
    finally:
        reset_permission_matrix(db)


def test_migrate_actor_email(db: Session) -> None:
    reset_permission_matrix(db)
    try:
        user = crud.create_user(
            session=db,
            user_create=UserCreate(
                email=f"actor-{random_lower_string()}@example.com",
                password=f"Act1-{random_lower_string()[:8]}",
                group=UserGroup.ADMIN,
            ),
        )
        assert main(["--actor-email", user.email]) == 0
        db.expire_all()
        row = db.exec(select(RolePermission)).first()
        assert row is not None
        assert row.updated_by == user.id
        assert main(["--actor-email", "missing-actor@example.com"]) == 1
    finally:
        reset_permission_matrix(db)
