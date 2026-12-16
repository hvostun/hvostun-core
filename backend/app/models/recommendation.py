import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy import text as sql_text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models.base import UUID_PK_KWARGS, TimestampMixin


class RecommendationStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CANCELED = "canceled"


RECOMMENDATION_STATUS_LABELS: dict[RecommendationStatus, str] = {
    RecommendationStatus.DRAFT: "на модерацию",
    RecommendationStatus.ACTIVE: "видна всем",
    RecommendationStatus.CANCELED: "отклонена",
}


class Recommendation(TimestampMixin, SQLModel, table=True):
    __tablename__ = "recommendations"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'active', 'canceled')",
            name="ck_recommendations_status",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    name: str = Field(sa_type=Text)
    slug: str = Field(unique=True, index=True, sa_type=Text)
    text: str = Field(sa_type=Text)
    description: str | None = Field(default=None, sa_type=Text)
    group: str = Field(
        default="other",
        sa_column=Column(
            "group",
            Text,
            nullable=False,
            server_default="other",
        ),
    )
    base_priority: int = Field(
        default=0,
        sa_column=Column(
            SmallInteger,
            nullable=False,
            server_default=sql_text("0"),
        ),
    )
    trigger_domains_json: list[Any] = Field(
        default_factory=list,
        sa_column=Column(
            JSONB,
            nullable=False,
            server_default=sql_text("'[]'::jsonb"),
        ),
    )
    mobile_content: dict[str, Any] | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    status: RecommendationStatus = Field(
        default=RecommendationStatus.DRAFT,
        sa_column=Column(
            "status",
            Text,
            nullable=False,
            server_default="draft",
        ),
    )


class RecommendationPublic(SQLModel):
    id: uuid.UUID
    name: str
    slug: str
    text: str
    description: str | None = None
    group: str
    status: RecommendationStatus
    created_at: datetime
    updated_at: datetime


class RecommendationsPublic(SQLModel):
    data: list[RecommendationPublic]
    count: int


class SessionRecommendation(TimestampMixin, SQLModel, table=True):
    __tablename__ = "session_recommendations"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "session_id",
            "recommendation_id",
            name="uq_session_recommendations_user_session_recommendation",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    user_id: uuid.UUID = Field(foreign_key="users.id", ondelete="RESTRICT", index=True)
    session_id: uuid.UUID = Field(
        foreign_key="survey_sessions.id",
        ondelete="RESTRICT",
        index=True,
    )
    recommendation_id: uuid.UUID = Field(
        foreign_key="recommendations.id",
        ondelete="RESTRICT",
        index=True,
    )
    chart_number: int
    weight: float
    comment: str | None = Field(default=None, sa_type=Text)


class SessionRecommendationPublic(SQLModel):
    id: uuid.UUID
    user_id: uuid.UUID
    session_id: uuid.UUID
    recommendation_id: uuid.UUID
    chart_number: int
    weight: float
    comment: str | None = None
    created_at: datetime
    updated_at: datetime


class SessionRecommendationsPublic(SQLModel):
    data: list[SessionRecommendationPublic]
    count: int


class SessionRecommendationItemPublic(SessionRecommendationPublic):
    recommendation_name: str
    recommendation_slug: str
    recommendation_text: str


class SessionRecommendationItemsPublic(SQLModel):
    data: list[SessionRecommendationItemPublic]
    count: int
