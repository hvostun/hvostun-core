import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, Index, Text, UniqueConstraint, text
from sqlmodel import Field, SQLModel

from app.models.base import UUID_PK_KWARGS, CreatedAtMixin, TimestampMixin


class DogStatus(StrEnum):
    SHELTER = "shelter"
    HOME = "home"
    BACK_SHELTER = "back_shelter"
    OVEREXPOSURE = "overexposure"
    UNKNOWN = "unknown"


class PlacementCode(StrEnum):
    SHELTER_STARTED = "shelter_started"
    HOME_STARTED = "home_started"
    BACK_SHELTER = "back_shelter"
    OVEREXPOSURE_STARTED = "overexposure_started"


class Shelter(TimestampMixin, SQLModel, table=True):
    __tablename__ = "shelters"  # pyright: ignore[reportAssignmentType]

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    name: str = Field(sa_type=Text)
    description: str | None = Field(default=None, sa_type=Text)
    address: str | None = Field(default=None, sa_type=Text)
    contact_info: str | None = Field(default=None, sa_type=Text)


class Owner(TimestampMixin, SQLModel, table=True):
    __tablename__ = "owners"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        CheckConstraint(
            "cohort IN ('pilot', 'paid_partner', 'organic')",
            name="ck_owners_cohort",
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    name: str = Field(sa_type=Text)
    email: str | None = Field(default=None, max_length=255, unique=True)
    phone: str | None = Field(default=None, max_length=64)
    contact: str | None = Field(default=None, max_length=255)
    onboarding_completed: bool = Field(
        default=False,
        sa_column_kwargs={"nullable": False, "server_default": text("false")},
    )
    is_active: bool = Field(
        default=True,
        sa_column_kwargs={"nullable": False, "server_default": text("true")},
    )
    cohort: str = Field(
        default="pilot",
        sa_type=Text,
        sa_column_kwargs={"nullable": False, "server_default": text("'pilot'")},
    )
    utm_source: str | None = Field(default=None, sa_type=Text)
    utm_medium: str | None = Field(default=None, sa_type=Text)
    utm_campaign: str | None = Field(default=None, sa_type=Text)
    partner_code: str | None = Field(default=None, sa_type=Text)


class Dog(TimestampMixin, SQLModel, table=True):
    __tablename__ = "dogs"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (
        Index("ix_dogs_shelter_id", "shelter_id"),
        Index("ix_dogs_owner_id", "owner_id"),
        Index("ix_dogs_assigned_volunteer_id", "assigned_volunteer_id"),
        Index("ix_dogs_created_by_id", "created_by_id"),
        UniqueConstraint("pseudo_id", name="uq_dogs_pseudo_id"),
        UniqueConstraint("owner_id", "pseudo_id", name="uq_dogs_owner_pseudo"),
        CheckConstraint(
            "profile_status IN ('none', 'partial', 'done')",
            name="ck_dogs_profile_status",
        ),
        CheckConstraint(
            "age_bucket IS NULL OR age_bucket IN "
            "('under_6m', '6_12m', '1_3y', '3_7y', 'over_7y', 'unknown')",
            name="ck_dogs_age_bucket",
        ),
        CheckConstraint(
            "origin IS NULL OR origin IN "
            "('shelter', 'foster', 'street', 'previous_owner', 'breeder', 'other')",
            name="ck_dogs_origin",
        ),
        CheckConstraint(
            "first_dog_experience IS NULL OR first_dog_experience IN "
            "('yes', 'had_before', 'have_other_dogs')",
            name="ck_dogs_first_dog_experience",
        ),
        Index(
            "uq_dogs_owner_mobile_profile",
            "owner_id",
            unique=True,
            postgresql_where=text("profile_status IN ('partial', 'done')"),
        ),
    )

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    name: str = Field(sa_type=Text)
    sex: str | None = Field(default=None, sa_type=Text)
    neutered: bool | None = None
    status: DogStatus = Field(default=DogStatus.UNKNOWN, sa_type=Text)
    description: str | None = Field(default=None, sa_type=Text)
    shelter_id: uuid.UUID | None = Field(
        default=None, foreign_key="shelters.id", ondelete="RESTRICT"
    )
    assigned_volunteer_id: uuid.UUID | None = Field(
        default=None, foreign_key="users.id", ondelete="RESTRICT"
    )
    owner_id: uuid.UUID | None = Field(
        default=None, foreign_key="owners.id", ondelete="RESTRICT"
    )
    birthday: date | None = None
    status_at: date | None = None
    breed: str | None = Field(default=None, sa_type=Text)
    mixed: bool | None = None
    firstdog: bool = Field(
        default=True,
        sa_column_kwargs={"nullable": False, "server_default": "true"},
    )
    weight: float | None = None
    height: int | None = None
    history: str | None = Field(default=None, sa_type=Text)
    created_by_id: uuid.UUID | None = Field(
        default=None, foreign_key="users.id", ondelete="RESTRICT"
    )
    pseudo_id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        sa_column_kwargs={
            "nullable": False,
            "server_default": text("uuid_generate_v4()"),
        },
    )
    profile_status: str = Field(
        default="none",
        sa_type=Text,
        sa_column_kwargs={"nullable": False, "server_default": text("'none'")},
    )
    name_genitive: str | None = Field(default=None, sa_type=Text)
    age_bucket: str | None = Field(default=None, sa_type=Text)
    origin: str | None = Field(default=None, sa_type=Text)
    first_dog_experience: str | None = Field(default=None, sa_type=Text)
    home_since: date | None = None


class DogChip(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "dog_chips"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (Index("ix_dog_chips_dog_id", "dog_id"),)

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    dog_id: uuid.UUID = Field(foreign_key="dogs.id", ondelete="RESTRICT")
    system: str = Field(sa_type=Text)
    code: str = Field(sa_type=Text)


class PlacementEvent(CreatedAtMixin, SQLModel, table=True):
    __tablename__ = "placement_events"  # pyright: ignore[reportAssignmentType]
    __table_args__ = (Index("ix_placement_events_dog_id", "dog_id"),)

    id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        sa_column_kwargs=UUID_PK_KWARGS,
    )
    dog_id: uuid.UUID = Field(foreign_key="dogs.id", ondelete="RESTRICT")
    code: PlacementCode = Field(sa_type=Text)


class OwnerPublic(SQLModel):
    id: uuid.UUID
    name: str
    email: str | None = None
    phone: str | None = None
    contact: str | None = None
    created_at: datetime
    updated_at: datetime


class OwnersPublic(SQLModel):
    data: list[OwnerPublic]
    count: int


class DogPublic(SQLModel):
    id: uuid.UUID
    name: str
    sex: str | None = None
    neutered: bool | None = None
    status: DogStatus
    description: str | None = None
    shelter_id: uuid.UUID | None = None
    assigned_volunteer_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    birthday: date | None = None
    status_at: date | None = None
    breed: str | None = None
    mixed: bool | None = None
    firstdog: bool = True
    weight: float | None = None
    height: int | None = None
    history: str | None = None
    created_by_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class DogsPublic(SQLModel):
    data: list[DogPublic]
    count: int
