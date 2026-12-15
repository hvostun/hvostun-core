from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from sqlmodel import Session, select

from app import crud
from app.core.config import settings
from app.models import (
    Dictionary,
    Dog,
    Owner,
    Recommendation,
    SessionRecommendation,
    Survey,
    SurveySession,
    SurveyVersion,
    User,
    UserCreate,
)
from app.services.sessions import (
    UNANSWERED_FILTER,
    SessionRecommendationError,
    answer_progress,
    days_since_status,
    filter_session_answers,
    format_dog_age,
    parse_chart_number,
    parse_weight,
    recommendation_rule_violations,
    sessions_with_rule_violations,
)
from tests.utils.utils import random_lower_string


def test_days_since_status_counts_calendar_days() -> None:
    created = datetime(2026, 9, 25, 15, 0, tzinfo=UTC)
    assert days_since_status(date(2026, 9, 15), created) == 10
    assert days_since_status(None, created) is None
    assert days_since_status(date(2026, 9, 15), None) is None


def test_format_dog_age() -> None:
    assert format_dog_age(date(2024, 6, 25), date(2026, 9, 25)) == "2 г. 3 мес."
    assert format_dog_age(date(2026, 6, 25), date(2026, 9, 25)) == "3 мес."
    assert format_dog_age(None, date(2026, 9, 25)) == ""
    assert format_dog_age(date(2026, 10, 1), date(2026, 9, 25)) == ""


def test_parse_chart_and_weight() -> None:
    assert parse_chart_number("") == 0
    assert parse_chart_number("4") == 4
    assert parse_weight("") == 1.0
    assert parse_weight("0.4") == 0.4
    with pytest.raises(SessionRecommendationError, match="целым"):
        parse_chart_number("x")
    with pytest.raises(SessionRecommendationError, match="отрицательной"):
        parse_chart_number("-1")
    with pytest.raises(SessionRecommendationError, match="от 0 до 1"):
        parse_weight("1.5")


def test_filter_session_answers() -> None:
    first = SimpleNamespace(
        link=SimpleNamespace(group="Excitability"), display_value="3"
    )
    second = SimpleNamespace(link=SimpleNamespace(group="Aggression"), display_value="")
    rows = [first, second]  # type: ignore[list-item]
    assert filter_session_answers(rows, category="Excitability") == [first]
    assert filter_session_answers(rows, answer="3") == [first]
    assert filter_session_answers(rows, answer=UNANSWERED_FILTER) == [second]
    assert filter_session_answers(rows, category="Aggression", answer="3") == []


def test_answer_progress_maps_scale_and_skips_missing(db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    groups = {
        "Excitability": {"name": "Возбудимость", "color": "var(--bs-orange)"},
        "Aggression": {"name": "Агрессия", "color": "var(--bs-red)"},
    }
    row = db.get(Dictionary, "surveys_questions::group")
    if row is None:
        db.add(
            Dictionary(
                key="surveys_questions::group",
                value=groups,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    else:
        row.value = groups
        db.add(row)
    db.commit()
    config = {"min_value": 0, "max_value": 4}
    bar = answer_progress(db, {"value": 3}, config, "Excitability")
    assert bar["show_bar"] is True
    assert bar["percent"] == 70
    assert bar["color"] == "var(--bs-orange)"
    missing = answer_progress(db, {"value": -999}, config, "Aggression")
    assert missing["show_bar"] is False
    assert missing["color"] == "var(--bs-red)"
    empty = answer_progress(db, None, config, "other")
    assert empty["show_bar"] is False
    assert empty["color"] == "var(--bs-blue)"
    zero = answer_progress(db, {"value": 0}, {"min_value": -1, "max_value": 4}, "other")
    assert zero["show_bar"] is True
    assert zero["percent"] == 0


def test_recommendation_rule_violations_counts_total_and_high_priority() -> None:
    assert recommendation_rule_violations([]) == []
    assert recommendation_rule_violations([0, 0]) == []
    assert recommendation_rule_violations([0, 0, 1, 1, 1, 1]) == []
    assert recommendation_rule_violations([0]) == [
        "Высокая важность у 1 рекомендации, нужно ровно 2"
    ]
    assert recommendation_rule_violations([0, 0, 0]) == [
        "Высокая важность у 3 рекомендаций, нужно ровно 2"
    ]
    assert recommendation_rule_violations([1, 1]) == [
        "Высокая важность у 0 рекомендаций, нужно ровно 2"
    ]
    assert recommendation_rule_violations([0] * 11) == [
        "Рекомендаций 11, допустимо не более 6",
        "Высокая важность у 11 рекомендаций, нужно ровно 2",
    ]
    assert recommendation_rule_violations([0, 0, 1, 1, 1, 1, 1]) == [
        "Рекомендаций 7, допустимо не более 6"
    ]


def _limit_session(db: Session, name: str) -> SurveySession:
    owner = Owner(name=name)
    dog = Dog(name=name)
    survey = Survey(name=name, slug=f"limit-{random_lower_string()}")
    db.add(owner)
    db.add(dog)
    db.add(survey)
    db.commit()
    db.refresh(owner)
    db.refresh(dog)
    db.refresh(survey)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _limit_assignment(
    db: Session,
    *,
    user: User,
    session_row: SurveySession,
    chart_number: int,
) -> None:
    recommendation = Recommendation(
        name=f"Пункт {chart_number}",
        slug=f"limit-rec-{random_lower_string()}",
        text="Текст.",
    )
    db.add(recommendation)
    db.commit()
    db.refresh(recommendation)
    db.add(
        SessionRecommendation(
            user_id=user.id,
            session_id=session_row.id,
            recommendation_id=recommendation.id,
            chart_number=chart_number,
            weight=1.0,
        )
    )
    db.commit()


def test_sessions_with_rule_violations_ignores_other_users(db: Session) -> None:
    author = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"limits-{random_lower_string()}@example.com",
            password=f"Lim1-{random_lower_string()[:8]}",
        ),
    )
    other = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"other-{random_lower_string()}@example.com",
            password=f"Lim1-{random_lower_string()[:8]}",
        ),
    )
    broken = _limit_session(db, "С нарушением")
    valid = _limit_session(db, "Без нарушения")
    _limit_assignment(db, user=author, session_row=broken, chart_number=0)
    _limit_assignment(db, user=author, session_row=valid, chart_number=0)
    _limit_assignment(db, user=author, session_row=valid, chart_number=0)
    for _ in range(3):
        _limit_assignment(db, user=other, session_row=valid, chart_number=0)

    assert sessions_with_rule_violations(db, author.id) == {broken.id}
    assert sessions_with_rule_violations(db, author.id, [valid.id]) == set()
    assert sessions_with_rule_violations(db, author.id, []) == set()
    assert sessions_with_rule_violations(db, other.id) == {valid.id}
