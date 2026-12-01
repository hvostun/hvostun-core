"""Create role_permissions.

Revision ID: 0025_role_permissions
Revises: 0024_session_recs_rename

Schema only. Rows are filled by scripts/migrate_role_permissions.py.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.alembic.ops import created_at, updated_at

revision = "0025_role_permissions"
down_revision = "0024_session_recs_rename"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "role_permissions",
        sa.Column("role", sa.String(length=255), nullable=False),
        sa.Column("permission", sa.String(length=128), nullable=False),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        created_at(),
        updated_at(),
        sa.PrimaryKeyConstraint("role", "permission", name="pk_role_permissions"),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name="fk_role_permissions_updated_by",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "\"role\" IN ('admin', 'expert', 'moderator', 'auditor')",
            name="ck_role_permissions_role",
        ),
    )
    op.create_index(
        "ix_role_permissions_updated_by",
        "role_permissions",
        ["updated_by"],
    )


def downgrade() -> None:
    op.drop_index("ix_role_permissions_updated_by", table_name="role_permissions")
    op.drop_table("role_permissions")
