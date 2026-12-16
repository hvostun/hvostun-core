import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import UUID_PK_KWARGS, CreatedAtMixin, TimestampMixin


class AuthOtpCode(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "auth_otp_codes"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        Index("ix_auth_otp_codes_email_created", "email", "created_at"),
        Index("ix_auth_otp_codes_ip_created", "ip_address", "created_at"),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    email: str = Field(sa_type=Text)
    code_hash: str = Field(sa_type=Text)
    attempts: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default=sql_text("0")),
    )
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    consumed_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    invalidated_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    ip_address: str | None = Field(default=None, sa_type=Text)
    attribution_json: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )


class OwnerSession(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "owner_sessions"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (Index("ix_owner_sessions_owner_id", "owner_id"),)

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    token_hash: str = Field(unique=True, sa_type=Text)
    expires_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    last_seen_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
        sa_column_kwargs={"nullable": False, "server_default": sql_text("now()")},
    )
    revoked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )


class OwnerConsent(SQLModel, table=True):
    __tablename__ = "owner_consents"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (Index("ix_owner_consents_email", "email"),)

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID | None = Field(
        default=None, foreign_key="owners.id", ondelete="RESTRICT"
    )
    email: str = Field(sa_type=Text)
    consent_version: str = Field(sa_type=Text)
    ip_address: str | None = Field(default=None, sa_type=Text)
    user_agent: str | None = Field(default=None, sa_type=Text)
    accepted_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
        sa_column_kwargs={"nullable": False, "server_default": sql_text("now()")},
    )


class Portrait(TimestampMixin, SQLModel, table=True):
    __tablename__ = "portraits"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_portraits_status",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    session_id: uuid.UUID = Field(
        foreign_key="survey_sessions.id", unique=True, ondelete="RESTRICT"
    )
    status: str = Field(sa_type=Text)
    blocks_json: list[Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    model_version: str | None = Field(default=None, sa_type=Text)


class DynamicsReport(TimestampMixin, SQLModel, table=True):
    __tablename__ = "dynamics_reports"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "status IN ('building', 'ready', 'failed')",
            name="ck_dynamics_reports_status",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    curr_session_id: uuid.UUID = Field(
        foreign_key="survey_sessions.id", unique=True, ondelete="RESTRICT"
    )
    prev_session_id: uuid.UUID = Field(
        foreign_key="survey_sessions.id", ondelete="RESTRICT"
    )
    status: str = Field(sa_type=Text)
    summary: str | None = Field(default=None, sa_type=Text)
    unchanged_count: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default=sql_text("0")),
    )
    changes_json: list[Any] = Field(
        default_factory=list,
        sa_column=Column(
            JSONB,
            nullable=False,
            server_default=sql_text("'[]'::jsonb"),
        ),
    )


class UxLiteResponse(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "ux_lite_responses"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "dog_pseudo_id",
            "cycle_number",
            name="uq_ux_lite_owner_dog_cycle",
        ),
        ForeignKeyConstraint(
            ["owner_id", "dog_pseudo_id"],
            ["dogs.owner_id", "dogs.pseudo_id"],
            name="fk_ux_lite_dog_pseudo",
            ondelete="RESTRICT",
        ),
        CheckConstraint("cycle_number >= 2", name="ck_ux_lite_cycle"),
        CheckConstraint(
            "status IN ('submitted', 'skipped')",
            name="ck_ux_lite_status",
        ),
        CheckConstraint(
            "q1_usefulness IS NULL OR q1_usefulness BETWEEN 1 AND 5",
            name="ck_ux_lite_q1",
        ),
        CheckConstraint(
            "q2_ease IS NULL OR q2_ease BETWEEN 1 AND 5",
            name="ck_ux_lite_q2",
        ),
        CheckConstraint(
            "(status = 'submitted' AND q1_usefulness IS NOT NULL "
            "AND q2_ease IS NOT NULL) OR (status = 'skipped' "
            "AND q1_usefulness IS NULL AND q2_ease IS NULL)",
            name="ck_ux_lite_answers",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    dog_pseudo_id: uuid.UUID
    cycle_number: int
    status: str = Field(sa_type=Text)
    q1_usefulness: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    q2_ease: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    score_total: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    score_usefulness: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    score_ease: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )


class AbRandomizationStratum(SQLModel, table=True):
    __tablename__ = "ab_randomization_strata"  # pyright: ignore[reportAssignmentType]

    stratum_key: str = Field(primary_key=True, sa_type=Text)
    assigned_count: int = Field(
        default=0,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("0")},
    )
    updated_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
        sa_column_kwargs={"nullable": False, "server_default": sql_text("now()")},
    )


class OwnerPlan(TimestampMixin, SQLModel, table=True):
    __tablename__ = "owner_plans"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "status IN ('preparing', 'active', 'stage_done')",
            name="ck_owner_plans_status",
        ),
        CheckConstraint(
            "plan_layout_variant IN ('focused_2', 'open_top10')",
            name="ck_owner_plans_variant",
        ),
        CheckConstraint(
            "monthly_not_fit_used BETWEEN 0 AND 2",
            name="ck_owner_plans_not_fit_used",
        ),
    )

    owner_id: uuid.UUID = Field(
        primary_key=True, foreign_key="owners.id", ondelete="RESTRICT"
    )
    status: str = Field(
        default="preparing",
        sa_type=Text,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("'preparing'")},
    )
    plan_layout_variant: str = Field(
        default="focused_2",
        sa_type=Text,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("'focused_2'")},
    )
    recs_issued_count: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default=sql_text("0")),
    )
    randomization_stratum: str | None = Field(default=None, sa_type=Text)
    randomization_seq: int | None = None
    randomization_seed: str | None = Field(default=None, sa_type=Text)
    randomized_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    monthly_not_fit_used: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default=sql_text("0")),
    )
    recheck_due_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )


class OwnerRecommendation(TimestampMixin, SQLModel, table=True):
    __tablename__ = "owner_recommendations"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "recommendation_id",
            name="uq_owner_recommendations_owner_recommendation",
        ),
        Index(
            "ix_owner_recommendations_owner_status_order",
            "owner_id",
            "status",
            "queue_order",
        ),
        CheckConstraint(
            "status IN ('pending', 'new', 'in_progress', 'helped', 'partial', 'not_fit')",
            name="ck_owner_recommendations_status",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    cycle_number: int = Field(
        default=1,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("1")},
    )
    recommendation_id: uuid.UUID = Field(
        foreign_key="recommendations.id", ondelete="RESTRICT"
    )
    queue_order: int
    status: str = Field(sa_type=Text)
    returned: bool = Field(
        default=False,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("false")},
    )
    checked_items_json: dict[str, Any] = Field(
        default_factory=dict,
        sa_column=Column(
            JSONB,
            nullable=False,
            server_default=sql_text("'{}'::jsonb"),
        ),
    )
    checklist_checked_count: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    checklist_total_count: int | None = Field(
        default=None,
        sa_column=Column(SmallInteger, nullable=True),
    )
    checklist_progress_pct: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    verified_completed: bool | None = None
    comment: str | None = Field(default=None, sa_type=Text)
    issued_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    taken_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    first_checked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    last_checked_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )
    result_at: datetime | None = Field(
        default=None,
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
    )


class KnowledgeArticle(SQLModel, table=True):
    __tablename__ = "knowledge_articles"  # pyright: ignore[reportAssignmentType]

    id: str = Field(primary_key=True, sa_type=Text)
    category: str = Field(sa_type=Text)
    read_time: str = Field(sa_type=Text)
    title: str = Field(sa_type=Text)
    subtitle: str = Field(sa_type=Text)
    lead: str = Field(sa_type=Text)
    sections_json: list[Any] = Field(sa_column=Column(JSONB, nullable=False))
    takeaway: str = Field(sa_type=Text)
    sort_order: int = Field(
        default=0,
        sa_column=Column(SmallInteger, nullable=False, server_default=sql_text("0")),
    )
    is_published: bool = Field(
        default=True,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("true")},
    )


class ChatMessage(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "chat_messages"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        UniqueConstraint("owner_id", "client_id", name="uq_chat_messages_owner_client"),
        Index("ix_chat_messages_owner_created", "owner_id", "created_at"),
        CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role"),
        CheckConstraint(
            "kind IS NULL OR kind IN ('answer', 'off_topic', 'no_answer', 'urgent')",
            name="ck_chat_messages_kind",
        ),
        CheckConstraint(
            "status IN ('ok', 'timeout')",
            name="ck_chat_messages_status",
        ),
        CheckConstraint(
            "rating IS NULL OR rating IN ('up', 'down')",
            name="ck_chat_messages_rating",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    owner_id: uuid.UUID = Field(foreign_key="owners.id", ondelete="RESTRICT")
    client_id: str | None = Field(default=None, sa_type=Text)
    role: str = Field(sa_type=Text)
    text: str = Field(sa_type=Text)
    kind: str | None = Field(default=None, sa_type=Text)
    status: str = Field(
        default="ok",
        sa_type=Text,
        sa_column_kwargs={"nullable": False, "server_default": sql_text("'ok'")},
    )
    context_json: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    rating: str | None = Field(default=None, sa_type=Text)
    feedback_comment: str | None = Field(default=None, sa_type=Text)
    assistant_version: str | None = Field(default=None, sa_type=Text)
    books_version: str | None = Field(default=None, sa_type=Text)


class AnalyticsEvent(SQLModel, table=True):
    __tablename__ = "analytics_events"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        Index("ix_analytics_events_name_created", "name", "created_at"),
        Index("ix_analytics_events_owner_created", "owner_id", "created_at"),
    )

    id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger, primary_key=True, autoincrement=True),
    )
    owner_id: uuid.UUID | None = Field(
        default=None, foreign_key="owners.id", ondelete="RESTRICT"
    )
    name: str = Field(sa_type=Text)
    screen: str | None = Field(default=None, sa_type=Text)
    payload: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    created_at: datetime = Field(
        sa_type=DateTime(timezone=True),  # type: ignore[call-overload]  # ty: ignore[invalid-argument-type]
        sa_column_kwargs={"nullable": False, "server_default": sql_text("now()")},
    )
