import uuid

from sqlalchemy import CheckConstraint, Column, String
from sqlmodel import Field, SQLModel

from app.models.base import TimestampMixin
from app.models.user import UserGroup


class RolePermission(TimestampMixin, SQLModel, table=True):
    __tablename__ = "role_permissions"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "\"role\" IN ('admin', 'expert', 'moderator', 'auditor')",
            name="ck_role_permissions_role",
        ),
    )

    role: UserGroup = Field(
        sa_column=Column("role", String(255), primary_key=True, nullable=False),
    )
    permission: str = Field(
        sa_column=Column("permission", String(128), primary_key=True, nullable=False),
    )
    allowed: bool = Field(nullable=False)
    updated_by: uuid.UUID | None = Field(
        default=None,
        foreign_key="users.id",
        ondelete="RESTRICT",
        index=True,
    )
