"""Add mobile profile columns on owners, dogs, recommendations, and sessions.

Revision ID: 0026_mobile_profile_columns
Revises: 0025_role_permissions
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0026_mobile_profile_columns"
down_revision = "0025_role_permissions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "owners",
        sa.Column(
            "onboarding_completed",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "owners",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
    )
    op.add_column(
        "owners",
        sa.Column(
            "cohort",
            sa.Text(),
            nullable=False,
            server_default="pilot",
        ),
    )
    op.create_check_constraint(
        "ck_owners_cohort",
        "owners",
        "cohort IN ('pilot', 'paid_partner', 'organic')",
    )
    op.add_column("owners", sa.Column("utm_source", sa.Text(), nullable=True))
    op.add_column("owners", sa.Column("utm_medium", sa.Text(), nullable=True))
    op.add_column("owners", sa.Column("utm_campaign", sa.Text(), nullable=True))
    op.add_column("owners", sa.Column("partner_code", sa.Text(), nullable=True))

    op.add_column(
        "dogs",
        sa.Column(
            "pseudo_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("uuid_generate_v4()"),
        ),
    )
    op.create_unique_constraint("uq_dogs_pseudo_id", "dogs", ["pseudo_id"])
    op.create_unique_constraint(
        "uq_dogs_owner_pseudo", "dogs", ["owner_id", "pseudo_id"]
    )
    op.add_column(
        "dogs",
        sa.Column(
            "profile_status",
            sa.Text(),
            nullable=False,
            server_default="none",
        ),
    )
    op.create_check_constraint(
        "ck_dogs_profile_status",
        "dogs",
        "profile_status IN ('none', 'partial', 'done')",
    )
    op.add_column("dogs", sa.Column("name_genitive", sa.Text(), nullable=True))
    op.add_column("dogs", sa.Column("age_bucket", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_dogs_age_bucket",
        "dogs",
        "age_bucket IS NULL OR age_bucket IN "
        "('under_6m', '6_12m', '1_3y', '3_7y', 'over_7y', 'unknown')",
    )
    op.add_column("dogs", sa.Column("origin", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_dogs_origin",
        "dogs",
        "origin IS NULL OR origin IN "
        "('shelter', 'foster', 'street', 'previous_owner', 'breeder', 'other')",
    )
    op.add_column("dogs", sa.Column("first_dog_experience", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_dogs_first_dog_experience",
        "dogs",
        "first_dog_experience IS NULL OR first_dog_experience IN "
        "('yes', 'had_before', 'have_other_dogs')",
    )
    op.add_column("dogs", sa.Column("home_since", sa.Date(), nullable=True))
    op.create_index(
        "uq_dogs_owner_mobile_profile",
        "dogs",
        ["owner_id"],
        unique=True,
        postgresql_where=sa.text("profile_status IN ('partial', 'done')"),
    )

    op.add_column(
        "recommendations",
        sa.Column(
            "base_priority",
            sa.SmallInteger(),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "recommendations",
        sa.Column(
            "trigger_domains_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "recommendations",
        sa.Column("mobile_content", postgresql.JSONB(), nullable=True),
    )

    op.add_column(
        "survey_sessions", sa.Column("cycle_number", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        "ck_survey_sessions_cycle_positive",
        "survey_sessions",
        "cycle_number IS NULL OR cycle_number > 0",
    )
    op.create_index(
        "uq_survey_sessions_owner_cycle",
        "survey_sessions",
        ["owner_id", "cycle_number"],
        unique=True,
        postgresql_where=sa.text("cycle_number IS NOT NULL"),
    )
    op.add_column(
        "survey_sessions", sa.Column("farthest_position", sa.Text(), nullable=True)
    )
    op.add_column(
        "survey_sessions",
        sa.Column("intake_json", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "survey_sessions",
        sa.Column(
            "free_answers_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "survey_sessions",
        sa.Column("domain_scores_json", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "survey_sessions",
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("survey_sessions", "finished_at")
    op.drop_column("survey_sessions", "domain_scores_json")
    op.drop_column("survey_sessions", "free_answers_json")
    op.drop_column("survey_sessions", "intake_json")
    op.drop_column("survey_sessions", "farthest_position")
    op.drop_index("uq_survey_sessions_owner_cycle", table_name="survey_sessions")
    op.drop_constraint(
        "ck_survey_sessions_cycle_positive", "survey_sessions", type_="check"
    )
    op.drop_column("survey_sessions", "cycle_number")

    op.drop_column("recommendations", "mobile_content")
    op.drop_column("recommendations", "trigger_domains_json")
    op.drop_column("recommendations", "base_priority")

    op.drop_index("uq_dogs_owner_mobile_profile", table_name="dogs")
    op.drop_column("dogs", "home_since")
    op.drop_constraint("ck_dogs_first_dog_experience", "dogs", type_="check")
    op.drop_column("dogs", "first_dog_experience")
    op.drop_constraint("ck_dogs_origin", "dogs", type_="check")
    op.drop_column("dogs", "origin")
    op.drop_constraint("ck_dogs_age_bucket", "dogs", type_="check")
    op.drop_column("dogs", "age_bucket")
    op.drop_column("dogs", "name_genitive")
    op.drop_constraint("ck_dogs_profile_status", "dogs", type_="check")
    op.drop_column("dogs", "profile_status")
    op.drop_constraint("uq_dogs_owner_pseudo", "dogs", type_="unique")
    op.drop_constraint("uq_dogs_pseudo_id", "dogs", type_="unique")
    op.drop_column("dogs", "pseudo_id")

    op.drop_column("owners", "partner_code")
    op.drop_column("owners", "utm_campaign")
    op.drop_column("owners", "utm_medium")
    op.drop_column("owners", "utm_source")
    op.drop_constraint("ck_owners_cohort", "owners", type_="check")
    op.drop_column("owners", "cohort")
    op.drop_column("owners", "is_active")
    op.drop_column("owners", "onboarding_completed")
