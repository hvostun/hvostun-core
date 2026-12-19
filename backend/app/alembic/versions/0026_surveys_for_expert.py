"""Add surveys.for_expert.

Revision ID: 0026_surveys_for_expert
Revises: 0025_role_permissions

Schema only. Existing surveys stay in markup until the flag is turned off.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026_surveys_for_expert"
down_revision = "0025_role_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "surveys",
        sa.Column(
            "for_expert",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("surveys", "for_expert")
