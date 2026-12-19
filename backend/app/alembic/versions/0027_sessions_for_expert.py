"""Add survey_sessions.for_expert.

Revision ID: 0027_sessions_for_expert
Revises: 0026_surveys_for_expert

Schema only. Existing sessions stay in markup until a later update turns
the flag off.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027_sessions_for_expert"
down_revision = "0026_surveys_for_expert"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "survey_sessions",
        sa.Column(
            "for_expert",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )


def downgrade() -> None:
    op.drop_column("survey_sessions", "for_expert")
