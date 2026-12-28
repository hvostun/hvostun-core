import re
import uuid
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlmodel import Session, select

from app import crud
from app.admin.deps import COOKIE_NAME, CSRF_COOKIE_NAME
from app.core.config import settings
from app.models import (
    AnswerEvent,
    Dictionary,
    Dog,
    Owner,
    Question,
    Recommendation,
    RecommendationStatus,
    Scale,
    SessionRecommendation,
    Shelter,
    Survey,
    SurveyQuestion,
    SurveySession,
    SurveyVersion,
    User,
    UserCreate,
    UserGroup,
)
from app.services.dictionaries import (
    RECOMMENDATIONS_CATEGORIES_KEY,
    SURVEYS_QUESTIONS_CONSTS_KEY,
    SURVEYS_QUESTIONS_GROUP_KEY,
)
from app.services.permissions import (
    CONFIGURABLE_ROLES,
    DEFAULT_ROLE_PERMISSIONS,
    Permission,
    reset_permission_matrix,
)
from app.services.rag_compare import RagAnswer
from app.services.sessions import (
    days_since_status,
    format_dog_age,
    session_calendar_date,
)
from tests.utils.utils import random_lower_string


def post(
    client: TestClient,
    url: str,
    data: dict[str, str] | None = None,
    **kwargs: Any,
) -> Response:
    if CSRF_COOKIE_NAME not in client.cookies:
        client.get("/login")
    payload: dict[str, str] = {"csrf_token": client.cookies[CSRF_COOKIE_NAME]}
    if data:
        payload.update(data)
    return client.post(url, data=payload, **kwargs)


def test_login_page_is_html(client: TestClient) -> None:
    response = client.get("/login")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Войти" in response.text
    assert 'name="csrf_token"' in response.text
    assert CSRF_COOKIE_NAME in client.cookies
    assert "/static/theme.css" in response.text
    theme = client.get("/static/theme.css")
    assert theme.status_code == 200
    assert "--primary:" in theme.text
    assert "--bs-primary:" in theme.text


def test_dogs_redirects_without_cookie(client: TestClient) -> None:
    response = client.get("/dogs", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_sets_cookie_and_opens_dogs(client: TestClient) -> None:
    response = post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert COOKIE_NAME in response.cookies
    dogs = client.get("/dogs")
    assert dogs.status_code == 200
    assert "Собаки" in dogs.text
    assert "Владелец" in dogs.text
    assert "Приют" in dogs.text
    assert "owner_id" not in dogs.text
    assert "shelter_id" not in dogs.text


def test_dogs_page_shows_owner_name(client: TestClient, db: Session) -> None:
    owner = Owner(name="Teacher")
    shelter = Shelter(name="Приют Север")
    db.add(owner)
    db.add(shelter)
    db.commit()
    db.refresh(owner)
    db.refresh(shelter)
    dog = Dog(name="Rex", owner_id=owner.id, shelter_id=shelter.id)
    db.add(dog)
    db.commit()
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    dogs = client.get("/dogs")
    assert dogs.status_code == 200
    assert "Teacher" in dogs.text
    assert "Приют Север" in dogs.text
    assert f"/dogs/{dog.id}" in dogs.text
    assert str(owner.id) not in dogs.text
    assert str(shelter.id) not in dogs.text
    db.delete(dog)
    db.delete(owner)
    db.delete(shelter)
    db.commit()


def test_dog_detail_shows_edit_form(client: TestClient, db: Session) -> None:
    owner = Owner(name="Edit Owner")
    shelter = Shelter(name="Приют Юг")
    db.add(owner)
    db.add(shelter)
    db.commit()
    db.refresh(owner)
    db.refresh(shelter)
    dog = Dog(
        name="Edit Dog",
        sex="female",
        breed="метис",
        status="home",
        owner_id=owner.id,
        shelter_id=shelter.id,
        birthday=date(2024, 6, 20),
        status_at=date(2026, 9, 10),
    )
    db.add(dog)
    db.commit()
    db.refresh(dog)
    _login_superuser(client)
    page = client.get(f"/dogs/{dog.id}")
    assert page.status_code == 200
    assert "Edit Dog" in page.text
    assert "Сохранить" in page.text
    assert "Приют Юг" in page.text
    assert "Edit Owner" in page.text
    assert 'name="status_at"' in page.text
    missing = client.get(f"/dogs/{uuid.uuid4()}")
    assert missing.status_code == 404


def test_dog_update_saves_fields(client: TestClient, db: Session) -> None:
    owner = Owner(name="New Owner")
    shelter = Shelter(name="Новый приют")
    db.add(owner)
    db.add(shelter)
    db.commit()
    db.refresh(owner)
    db.refresh(shelter)
    dog = Dog(name="Before", status="unknown")
    db.add(dog)
    db.commit()
    db.refresh(dog)
    _login_superuser(client)
    response = post(
        client,
        f"/dogs/{dog.id}",
        data={
            "name": "After",
            "sex": "male",
            "neutered": "true",
            "status": "shelter",
            "description": "после правки",
            "shelter_id": str(shelter.id),
            "assigned_volunteer_id": "",
            "owner_id": str(owner.id),
            "birthday": "2023-01-15",
            "status_at": "2026-09-01",
            "breed": "лабрадор",
            "mixed": "false",
            "weight": "10",
            "height": "50",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.refresh(dog)
    assert dog.name == "After"
    assert dog.sex == "male"
    assert dog.neutered is True
    assert dog.status == "shelter"
    assert dog.description == "после правки"
    assert dog.shelter_id == shelter.id
    assert dog.owner_id == owner.id
    assert dog.birthday == date(2023, 1, 15)
    assert dog.status_at == date(2026, 9, 1)
    assert dog.breed == "лабрадор"
    assert dog.mixed is False


def test_dog_update_rejects_empty_name(client: TestClient, db: Session) -> None:
    dog = Dog(name="Keep Name", status="unknown")
    db.add(dog)
    db.commit()
    db.refresh(dog)
    _login_superuser(client)
    response = post(
        client,
        f"/dogs/{dog.id}",
        data={
            "name": "   ",
            "sex": "",
            "neutered": "",
            "status": "unknown",
            "description": "",
            "shelter_id": "",
            "assigned_volunteer_id": "",
            "owner_id": "",
            "birthday": "",
            "status_at": "",
            "breed": "",
            "mixed": "",
        },
    )
    assert response.status_code == 400
    assert "Имя обязательно" in response.text
    db.refresh(dog)
    assert dog.name == "Keep Name"


def test_dog_detail_lists_sessions_and_hides_rag_when_unset(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RAG_URL", None)
    owner = Owner(name="Анкетный владелец")
    dog = Dog(name="Анкетный пёс", status="unknown", owner_id=None)
    survey = Survey(name="Анкеты собаки", slug=f"dog-sessions-{uuid.uuid4()}")
    db.add(owner)
    db.add(dog)
    db.add(survey)
    db.commit()
    db.refresh(owner)
    db.refresh(dog)
    db.refresh(survey)
    dog.owner_id = owner.id
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
        created_at=datetime(2026, 11, 2, tzinfo=UTC),
    )
    db.add(row)
    db.commit()
    _login_superuser(client)
    page = client.get(f"/dogs/{dog.id}")
    assert page.status_code == 200
    assert "Анкеты" in page.text
    assert f"/sessions/{row.id}" in page.text
    assert "02.11.2026" in page.text
    assert "draft" in page.text
    assert "RAG не настроен" in page.text
    assert "Собрать ответ" not in page.text


def test_dog_ask_renders_bypass_and_hybrid(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "RAG_URL", "http://rag.test")
    dog = Dog(name="Сравниваемый", status="unknown", description="рыжая")
    db.add(dog)
    db.commit()
    db.refresh(dog)

    async def fake_ask(
        question: str, system_prompt: str
    ) -> tuple[RagAnswer, RagAnswer]:
        assert question == "Как гулять?"
        assert "Сравниваемый" in system_prompt
        assert "рыжая" in system_prompt
        return (
            RagAnswer("bypass", "ответ без базы", None),
            RagAnswer("hybrid", "ответ с базой", None),
        )

    monkeypatch.setattr("app.admin.routes.dogs.rag_compare.ask_both", fake_ask)
    _login_superuser(client)
    response = post(
        client,
        f"/dogs/{dog.id}/ask",
        data={"question": "Как гулять?"},
    )
    assert response.status_code == 200
    assert "Без RAG (bypass)" in response.text
    assert "ответ без базы" in response.text
    assert "RAG (hybrid)" in response.text
    assert "ответ с базой" in response.text
    assert "system_prompt" in response.text
    assert "Сравниваемый" in response.text


def test_sessions_page_shows_related_names(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    owner = Owner(name="Владелец сессии")
    dog = Dog(name="Rex Sessions")
    survey = Survey(name="C-BARQ Sessions", slug="cbarq-sessions-admin")
    db.add(owner)
    db.add(dog)
    db.add(survey)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    version = SurveyVersion(
        survey_id=survey.id, version_num=1, description=survey.description
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    sessions = client.get("/sessions", params={"filled": "0"})
    assert sessions.status_code == 200
    assert "Моя оценка" in sessions.text
    assert "Собака" in sessions.text
    assert "Оценили" in sessions.text
    assert "<th>Кластер</th>" in sessions.text
    for removed in ("Статус", "Заполнил", "Анкета", "Рекомендации (кол-во)"):
        assert f"<th>{removed}</th>" not in sessions.text
    assert owner.name not in sessions.text
    assert "C-BARQ Sessions" not in sessions.text
    assert "Rex Sessions" in sessions.text
    assert str(session_row.id) in sessions.text
    assert str(user.id) not in sessions.text
    assert str(dog.id) not in sessions.text
    assert str(survey.id) not in sessions.text
    assert re.search(
        r"Rex Sessions</a>\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*0\s*</td>",
        sessions.text,
    )


def test_sessions_page_shows_recommendation_counts(
    client: TestClient, db: Session
) -> None:
    owner = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert owner
    session_owner = Owner(name="Владелец рекомендаций")
    other = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"rec-count-{random_lower_string()}@example.com",
            password=f"Pass1-{random_lower_string()[:8]}",
        ),
    )
    dog = Dog(name="Rex Rec Counts")
    survey = Survey(
        name="C-BARQ Rec Counts", slug=f"cbarq-rec-counts-{random_lower_string()}"
    )
    first = Recommendation(
        name="Первая",
        slug=f"first-{random_lower_string()}",
        text="Один.",
    )
    second = Recommendation(
        name="Вторая",
        slug=f"second-{random_lower_string()}",
        text="Два.",
    )
    db.add(session_owner)
    db.add(dog)
    db.add(survey)
    db.add(first)
    db.add(second)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(first)
    db.refresh(second)
    version = SurveyVersion(
        survey_id=survey.id, version_num=1, description=survey.description
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=session_owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    db.add(
        SessionRecommendation(
            user_id=owner.id,
            session_id=session_row.id,
            recommendation_id=first.id,
            chart_number=0,
            weight=1.0,
        )
    )
    db.add(
        SessionRecommendation(
            user_id=owner.id,
            session_id=session_row.id,
            recommendation_id=second.id,
            chart_number=1,
            weight=0.5,
        )
    )
    db.add(
        SessionRecommendation(
            user_id=other.id,
            session_id=session_row.id,
            recommendation_id=first.id,
            chart_number=0,
            weight=1.0,
        )
    )
    db.commit()
    empty_dog = Dog(name="Rex Without Recommendations")
    empty_session = SurveySession(
        owner_id=session_owner.id,
        dog_id=empty_dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(empty_dog)
    db.add(empty_session)
    db.commit()
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    sessions = client.get("/sessions", params={"mine": "", "filled": "0"})
    assert sessions.status_code == 200
    assert "Rex Rec Counts" in sessions.text
    assert re.search(
        r"Rex Rec Counts</a>\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*2\s*</td>",
        sessions.text,
    )
    assert 'name="has_my_recommendation"' not in sessions.text
    mine_row = re.search(r"Rex Rec Counts.*?</tr>", sessions.text, re.S)
    empty_row = re.search(r"Rex Without Recommendations.*?</tr>", sessions.text, re.S)
    assert mine_row is not None and "checked" in mine_row.group(0)
    assert empty_row is not None and "checked" not in empty_row.group(0)
    assert ">Оценили</a>" not in sessions.text
    assert "users_sort" not in sessions.text
    assert sessions.text.index("Rex Rec Counts") < sessions.text.index(
        "Rex Without Recommendations"
    )
    ignored_sort = client.get(
        "/sessions", params={"users_sort": "asc", "mine": "", "filled": "0"}
    )
    assert ignored_sort.text.index("Rex Rec Counts") < ignored_sort.text.index(
        "Rex Without Recommendations"
    )
    assert 'name="mine"' in sessions.text
    assert "Мои рекомендации" in sessions.text
    assert "Без моей рекомендации" in sessions.text
    only_mine = client.get("/sessions", params={"mine": "yes", "filled": "0"})
    assert "Rex Rec Counts" in only_mine.text
    assert "Rex Without Recommendations" not in only_mine.text
    assert 'value="yes" selected' in only_mine.text
    without_mine = client.get("/sessions", params={"mine": "no", "filled": "0"})
    assert "Rex Without Recommendations" in without_mine.text
    assert "Rex Rec Counts" not in without_mine.text
    assert 'value="no" selected' in without_mine.text


def test_session_detail_shows_scale_legend(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Legend Dog")
    survey = Survey(name="Legend Survey", slug="legend-session-admin")
    scale = Scale(
        name="Частота",
        type="integer",
        config={
            "min_value": -1,
            "max_value": 4,
            "legend": {
                "0": "Нет, никогда",
                "1": "Редко",
                "3": "Обычно",
            },
        },
    )
    group_labels = {
        "other": {"name": "Прочее", "color": "var(--bs-blue)"},
        "Excitability": {"name": "Возбудимость", "color": "var(--bs-orange)"},
    }
    group_row = db.get(Dictionary, "surveys_questions::group")
    if group_row is None:
        db.add(
            Dictionary(
                key="surveys_questions::group",
                value=group_labels,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    else:
        group_row.value = group_labels
        db.add(group_row)
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(
        survey_id=survey.id, version_num=1, description=survey.description
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    question = Question(text="Как часто лает?", scale_id=scale.id)
    db.add(question)
    db.commit()
    db.refresh(question)
    link = SurveyQuestion(
        survey_version_id=version.id,
        question_id=question.id,
        order_num=1,
        display_num=1,
        group="NotInDictionary",
    )
    db.add(link)
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    event = AnswerEvent(
        surveys_session_id=session_row.id,
        survey_version_id=version.id,
        question_id=question.id,
        value={"value": 3},
    )
    db.add(event)
    db.commit()
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    page = client.get(f"/sessions/{session_row.id}", params={"view": "flat"})
    assert page.status_code == 200
    assert "Как часто лает?" in page.text
    assert "Категория" in page.text
    assert "NotInDictionary" in page.text
    assert "Прочее" in page.text
    assert 'value="other"' in page.text
    assert "Обычно" in page.text
    assert "progress-bar" in page.text
    assert "width: 70%" in page.text
    assert re.search(r'aria-valuemax="100">7\s*</div>', page.text)
    assert "var(--bs-blue)" in page.text
    assert "Значение" in page.text
    assert "№ 1" in page.text
    assert "answer-item" in page.text
    assert "Все категории" in page.text
    assert "Все ответы" in page.text


def test_session_detail_hides_progress_for_missing_answer(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Missing Bar Dog")
    survey = Survey(
        name="Missing Bar Survey", slug=f"missing-bar-{random_lower_string()}"
    )
    scale = Scale(
        name="Балл",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    question = Question(text="Не применимо?", scale_id=scale.id)
    db.add(question)
    db.commit()
    db.refresh(question)
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=question.id,
            order_num=1,
            display_num=1,
            group="Aggression",
        )
    )
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    db.add(
        AnswerEvent(
            surveys_session_id=session_row.id,
            survey_version_id=version.id,
            question_id=question.id,
            value={"value": -999},
        )
    )
    db.commit()
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}", params={"view": "flat"})
    assert page.status_code == 200
    assert "Не применимо?" in page.text
    assert "progress-bar" not in page.text
    assert "—" in page.text


def test_session_detail_filters_questions_by_category_and_answer(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Filter Dog")
    survey = Survey(name="Filter Survey", slug=f"filter-{random_lower_string()}")
    scale = Scale(
        name="Балл",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    first = Question(text="Лает на гостей?", scale_id=scale.id)
    second = Question(text="Рычит на собак?", scale_id=scale.id)
    db.add(first)
    db.add(second)
    db.commit()
    db.refresh(first)
    db.refresh(second)
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=first.id,
            order_num=1,
            display_num=1,
            group="Excitability",
        )
    )
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=second.id,
            order_num=2,
            display_num=2,
            group="Aggression",
        )
    )
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    db.add(
        AnswerEvent(
            surveys_session_id=session_row.id,
            survey_version_id=version.id,
            question_id=first.id,
            value={"value": 3},
        )
    )
    db.commit()
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}", params={"view": "flat"})
    assert page.status_code == 200
    assert "Лает на гостей?" in page.text
    assert "Рычит на собак?" in page.text
    by_category = client.get(
        f"/sessions/{session_row.id}",
        params={"view": "flat", "category": "Excitability"},
    )
    assert by_category.status_code == 200
    assert "Лает на гостей?" in by_category.text
    assert "Рычит на собак?" not in by_category.text
    assert '<option value="7"' in page.text
    assert '<option value="3"' not in page.text
    by_answer = client.get(
        f"/sessions/{session_row.id}", params={"view": "flat", "answer": "7"}
    )
    assert "Лает на гостей?" in by_answer.text
    assert "Рычит на собак?" not in by_answer.text
    unanswered = client.get(
        f"/sessions/{session_row.id}",
        params={"view": "flat", "answer": "unanswered"},
    )
    assert "Рычит на собак?" in unanswered.text
    assert "Лает на гостей?" not in unanswered.text
    empty = client.get(
        f"/sessions/{session_row.id}",
        params={"view": "flat", "category": "Aggression", "answer": "3"},
    )
    assert "Нет вопросов по фильтру." in empty.text
    assert "Лает на гостей?" not in empty.text


def test_session_detail_shows_dog_facts(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(
        name="Facts Dog",
        sex="female",
        breed="метис",
        status="home",
        birthday=date(2024, 6, 20),
        status_at=date(2026, 9, 10),
        weight=12.5,
        height=48,
        history="из приюта",
    )
    survey = Survey(name="Facts Survey", slug=f"facts-{random_lower_string()}")
    db.add(
        Dictionary(
            key="dogs::sex",
            value={"female": "сука", "male": "кобель"},
            created_by=user.id,
            updated_by=user.id,
        )
    )
    db.add(
        Dictionary(
            key="dogs::status",
            value={"home": "дома", "shelter": "приют"},
            created_by=user.id,
            updated_by=user.id,
        )
    )
    db.add(dog)
    db.add(survey)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    expected_age = format_dog_age(
        dog.birthday, session_calendar_date(session_row.created_at)
    )
    expected_days = days_since_status(dog.status_at, session_row.created_at)
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert 'card-header">Facts Dog' in page.text
    assert page.text.index("Порода:") < page.text.index("Пол:")
    assert page.text.index("Пол:") < page.text.index("сука")
    assert "female" not in page.text
    assert "метис" in page.text
    assert "дома" in page.text
    assert "home" not in page.text
    assert expected_age in page.text
    assert str(expected_days) in page.text
    assert "12.5" in page.text
    assert "из приюта" in page.text


def test_answer_events_page_is_visible_to_logged_in_user(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Answer Event Dog")
    survey = Survey(name="Answer Event Survey", slug="answer-events-admin")
    scale = Scale(
        name="Тест",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    question = Question(text="Вопрос события", scale_id=scale.id)
    db.add(version)
    db.add(question)
    db.commit()
    db.refresh(version)
    db.refresh(question)
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=question.id,
            order_num=1,
            display_num=1,
        )
    )
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    event = AnswerEvent(
        surveys_session_id=session_row.id,
        survey_version_id=version.id,
        question_id=question.id,
        value={"value": 1},
    )
    db.add(event)
    db.commit()
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )
    page = client.get("/answer-events")
    assert page.status_code == 200
    assert "События ответов" in page.text
    assert str(event.id) in page.text


def test_users_page_shows_group(client: TestClient, db: Session) -> None:
    current = db.exec(
        select(User).where(User.email == settings.FIRST_SUPERUSER)
    ).first()
    assert current
    _login_superuser(client)
    page = client.get("/users")
    assert page.status_code == 200
    assert ">Группа<" in page.text
    assert "expert" in page.text
    assert "Создать администратора" in page.text
    assert f"/users/{current.id}" in page.text
    assert "/users/new" in page.text


def test_users_new_forbidden_for_non_superuser(client: TestClient, db: Session) -> None:
    password = f"Exp1-{random_lower_string()[:8]}"
    email = f"expert-{random_lower_string()}@example.com"
    crud.create_user(
        session=db,
        user_create=UserCreate(
            email=email,
            password=password,
            group=UserGroup.EXPERT,
        ),
    )
    post(client, "/login", data={"email": email, "password": password})
    page = client.get("/users/new", follow_redirects=False)
    assert page.status_code == 403
    create = post(
        client,
        "/users/new",
        data={
            "email": f"blocked-{random_lower_string()}@example.com",
            "password": "Secret12",
            "group": "expert",
            "is_active": "true",
            "is_superuser": "false",
        },
        follow_redirects=False,
    )
    assert create.status_code == 403


def test_admin_can_manage_regular_users_but_cannot_grant_superuser(
    client: TestClient, db: Session
) -> None:
    _login_admin(client, db)
    form = client.get("/users/new")
    assert form.status_code == 200
    assert 'name="is_superuser" value="false"' in form.text

    regular_email = f"regular-{random_lower_string()}@example.com"
    created = post(
        client,
        "/users/new",
        data={
            "email": regular_email,
            "password": "Secret12",
            "group": "expert",
            "is_active": "true",
            "is_superuser": "false",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    regular = db.exec(select(User).where(User.email == regular_email)).first()
    assert regular is not None
    assert regular.is_superuser is False

    blocked = post(
        client,
        "/users/new",
        data={
            "email": f"blocked-super-{random_lower_string()}@example.com",
            "password": "Secret12",
            "group": "admin",
            "is_active": "true",
            "is_superuser": "true",
        },
    )
    assert blocked.status_code == 403
    assert "Только суперпользователь" in blocked.text


def test_user_create_and_update(client: TestClient, db: Session) -> None:
    _login_superuser(client)
    form = client.get("/users/new")
    assert form.status_code == 200
    assert "Новый администратор" in form.text
    assert "Создать" in form.text
    email = f"new-admin-{random_lower_string()}@example.com"
    response = post(
        client,
        "/users/new",
        data={
            "email": email,
            "password": "Secret12",
            "full_name": "Новый",
            "group": "admin",
            "phone": "+7000",
            "contact": "telegram",
            "is_active": "true",
            "is_superuser": "false",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    created = db.exec(select(User).where(User.email == email)).first()
    assert created is not None
    assert created.group == UserGroup.ADMIN
    assert created.full_name == "Новый"
    assert created.phone == "+7000"
    assert created.is_superuser is False
    assert response.headers["location"] == f"/users/{created.id}"
    detail = client.get(f"/users/{created.id}")
    assert detail.status_code == 200
    assert created.email in detail.text
    assert "Сохранить" in detail.text
    update = post(
        client,
        f"/users/{created.id}",
        data={
            "email": email,
            "password": "",
            "full_name": "Обновлённый",
            "group": "expert",
            "phone": "+7111",
            "contact": "signal",
            "is_active": "true",
            "is_superuser": "false",
        },
        follow_redirects=False,
    )
    assert update.status_code == 303
    db.refresh(created)
    assert created.full_name == "Обновлённый"
    assert created.group == UserGroup.EXPERT
    assert created.phone == "+7111"


def test_user_create_rejects_duplicate_email(client: TestClient) -> None:
    _login_superuser(client)
    response = post(
        client,
        "/users/new",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": "Secret12",
            "full_name": "",
            "group": "expert",
            "phone": "",
            "contact": "",
            "is_active": "true",
            "is_superuser": "false",
        },
    )
    assert response.status_code == 400
    assert "уже занят" in response.text


def test_user_update_rejects_self_demote(client: TestClient, db: Session) -> None:
    current = db.exec(
        select(User).where(User.email == settings.FIRST_SUPERUSER)
    ).first()
    assert current
    _login_superuser(client)
    response = post(
        client,
        f"/users/{current.id}",
        data={
            "email": current.email,
            "password": "",
            "full_name": current.full_name or "",
            "group": current.group,
            "phone": current.phone or "",
            "contact": current.contact or "",
            "is_active": "true",
            "is_superuser": "false",
        },
    )
    assert response.status_code == 400
    assert "Нельзя снять у себя флаг суперпользователя" in response.text
    db.refresh(current)
    assert current.is_superuser is True


def _login_superuser(client: TestClient) -> None:
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
    )


def _create_owner(db: Session, name: str = "Владелец сессии") -> Owner:
    owner = Owner(name=name)
    db.add(owner)
    db.commit()
    db.refresh(owner)
    return owner


def _session_with_recommendation_catalog(
    db: Session,
) -> tuple[SurveySession, Recommendation, User]:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Rec Form Dog")
    survey = Survey(name="Rec Form Survey", slug=f"rec-form-{random_lower_string()}")
    recommendation = Recommendation(
        name="Короткая прогулка",
        slug=f"short-walk-{random_lower_string()}",
        text="Выходите на 10 минут.",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(dog)
    db.add(survey)
    db.add(recommendation)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(recommendation)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=_create_owner(db, "Владелец рекомендаций").id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    return session_row, recommendation, user


def test_session_detail_can_add_recommendation(client: TestClient, db: Session) -> None:
    _set_recommendation_categories(db)
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    recommendation.description = "Коротко прогуливаться"
    later = Recommendation(
        name="Яблоко",
        slug=f"apple-{random_lower_string()}",
        text="",
        group="Fear_Anxiety",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(recommendation)
    db.add(later)
    db.commit()
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert "Добавить рекомендацию" in page.text
    assert page.text.index("Добавить рекомендацию") < page.text.index(
        "Вопросы и ответы"
    )
    assert 'value="new"' in page.text
    assert "Создать новую" in page.text
    assert 'id="new-recommendation-form" hidden' in page.text
    assert 'id="new-recommendation-description"' in page.text
    assert 'name="description"' in page.text
    assert 'id="new-recommendation-group"' in page.text
    assert 'name="group"' in page.text
    assert 'id="new-recommendation-text"' not in page.text
    assert 'name="text"' not in page.text
    assert "представить собаку с этой карточки" in page.text
    assert "экспертное решение" in page.text
    assert "Важность" in page.text
    assert "Критичность" not in page.text
    assert "Другое" in page.text
    assert "Другое - Короткая прогулка" in page.text
    assert page.text.index("Другое - Короткая прогулка") < page.text.index(
        "Страх и тревожность - Яблоко"
    )
    assert recommendation.description not in page.text
    assert recommendation.slug not in page.text
    assert 'id="recommendations-accordion"' in page.text
    assert "accordion-item" in page.text
    assert (
        " open"
        not in page.text.split("recommendations-accordion", 1)[1].split(
            "</details>", 1
        )[0]
    )

    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id)},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/sessions/{session_row.id}"

    saved = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.session_id == session_row.id
        )
    ).first()
    assert saved is not None
    assert saved.user_id == user.id
    assert saved.recommendation_id == recommendation.id
    assert saved.comment is None
    assert saved.chart_number == 0
    assert saved.weight == 1.0
    saved_comment = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(saved.id)],
            "chart_number": ["2"],
            "weight": ["0.75"],
            "comment": ["приоритет на первую неделю"],
        },
        follow_redirects=False,
    )
    assert saved_comment.status_code == 303
    db.refresh(saved)
    assert saved.comment == "приоритет на первую неделю"
    assert saved.chart_number == 2
    assert saved.weight == 0.75

    detail = client.get(f"/sessions/{session_row.id}")
    assert detail.status_code == 200
    assert "Короткая прогулка" in detail.text
    assert "приоритет на первую неделю" in detail.text
    assert f"Автор рекомендации: {user.full_name or user.email}" in detail.text
    assert f'value="{recommendation.id}"' not in detail.text
    assert (
        " open"
        in detail.text.split("recommendations-accordion", 1)[1].split("</details>", 1)[
            0
        ]
    )


def test_session_new_recommendation_option_creates_and_assigns(
    client: TestClient, db: Session
) -> None:
    _set_recommendation_categories(db)
    session_row, _catalog, user = _session_with_recommendation_catalog(db)
    _login_superuser(client)
    missing = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": "new", "name": "", "description": ""},
    )
    assert missing.status_code == 400
    assert "Название и описание обязательны" in missing.text
    created = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={
            "catalog_id": "new",
            "name": "Тихий вход",
            "description": "Не встречайте у двери.",
            "group": "Fear_Anxiety",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    row = db.exec(
        select(Recommendation).where(Recommendation.name == "Тихий вход")
    ).one()
    assert row.description == "Не встречайте у двери."
    assert row.text == ""
    assert row.group == "Fear_Anxiety"
    unknown_group = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={
            "catalog_id": "new",
            "name": "Без категории",
            "description": "Текст",
            "group": "nope",
        },
    )
    assert unknown_group.status_code == 400
    assert "Неизвестная категория" in unknown_group.text
    assignment = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.recommendation_id == row.id
        )
    ).one()
    assert assignment.session_id == session_row.id
    assert assignment.user_id == user.id


def test_session_recommendations_sorted_by_added_at_desc(
    client: TestClient, db: Session
) -> None:
    session_row, first, _user = _session_with_recommendation_catalog(db)
    second = Recommendation(
        name="Длинная прогулка",
        slug=f"long-walk-{random_lower_string()}",
        text="Выходите на час.",
    )
    db.add(second)
    db.commit()
    db.refresh(second)
    other = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"other-{random_lower_string()}@example.com",
            password=f"Oth3r-{random_lower_string()[:8]}",
            group=UserGroup.EXPERT,
        ),
    )
    db.add(
        SessionRecommendation(
            id=uuid.UUID(int=2),
            user_id=other.id,
            session_id=session_row.id,
            recommendation_id=first.id,
            chart_number=0,
            weight=1.0,
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    db.add(
        SessionRecommendation(
            id=uuid.UUID(int=1),
            user_id=other.id,
            session_id=session_row.id,
            recommendation_id=second.id,
            chart_number=0,
            weight=1.0,
            created_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
    )
    db.commit()
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assigned = page.text.split("Назначенные", 1)[1]
    assert assigned.index("Длинная прогулка") < assigned.index("Короткая прогулка")
    assert "accordion-item" in page.text
    assert (
        " open"
        not in page.text.split("recommendations-accordion", 1)[1].split(
            "</details>", 1
        )[0]
    )


def test_session_recommendation_rejects_duplicate(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    db.add(
        SessionRecommendation(
            user_id=user.id,
            session_id=session_row.id,
            recommendation_id=recommendation.id,
            chart_number=0,
            weight=1.0,
        )
    )
    db.commit()
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id)},
    )
    assert response.status_code == 400
    assert "уже добавлена" in response.text


def test_user_can_delete_own_session_recommendation(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_superuser(client)
    row_id = row.id
    delete_path = f"/sessions/{session_row.id}/recommendations/{row_id}/delete"

    page = client.get(f"/sessions/{session_row.id}")
    assert delete_path in page.text
    response = post(client, delete_path, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/sessions/{session_row.id}"
    db.expire_all()
    assert db.get(SessionRecommendation, row_id) is None


def test_user_cannot_delete_another_users_session_recommendation(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, author = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=author.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_expert(client, db)
    delete_path = f"/sessions/{session_row.id}/recommendations/{row.id}/delete"

    page = client.get(f"/sessions/{session_row.id}")
    assert delete_path not in page.text
    assert f'name="recommendation_id" value="{row.id}"' not in page.text
    response = post(client, delete_path, follow_redirects=False)

    assert response.status_code == 403
    assert db.get(SessionRecommendation, row.id) is not None
    forged_update = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(row.id)],
            "chart_number": ["2"],
            "weight": ["0.5"],
            "comment": ["чужое изменение"],
        },
        follow_redirects=False,
    )
    assert forged_update.status_code == 403


def test_session_recommendation_can_be_updated(client: TestClient, db: Session) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=1,
        weight=1.0,
        comment="черновик",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert 'name="chart_number"' in page.text
    assert 'value="1" selected' in page.text
    assert 'type="hidden" name="weight"' in page.text
    assert 'type="range"' not in page.text
    assert "Критичность" not in page.text
    assert "видна всем" in page.text
    assert page.text.count("Сохранить") == 1
    accordion = page.text.split('id="recommendations-accordion"', 1)[1].split(
        "</details>", 1
    )[0]
    assert accordion.count("<form") == 1
    assert f'action="/sessions/{session_row.id}/recommendations/save"' in accordion
    assert (
        f'formaction="/sessions/{session_row.id}/recommendations">Добавить' in accordion
    )
    assert "formnovalidate>Сохранить" not in accordion
    header = page.text.split('id="recommendations-accordion"', 1)[0]
    assert 'form="session-recommendations"' in header
    assert "session-save" in header
    assert "btn-lg" in header
    assert "formnovalidate" in accordion.split("Удалить", 1)[0]
    assert f'/sessions/{session_row.id}/recommendations/{row.id}"' not in page.text
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(row.id)],
            "chart_number": ["3"],
            "weight": ["0.4"],
            "comment": ["обновлено"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.refresh(row)
    assert row.chart_number == 3
    assert row.weight == 0.4
    assert row.comment == "обновлено"


def test_session_recommendations_can_be_saved_together(
    client: TestClient, db: Session
) -> None:
    session_row, first, user = _session_with_recommendation_catalog(db)
    second = Recommendation(
        name="Тишина",
        slug=f"quiet-{random_lower_string()}",
        text="Не шумите.",
    )
    db.add(second)
    db.commit()
    db.refresh(second)
    first_row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=first.id,
        chart_number=0,
        weight=1.0,
        comment="черновик 1",
    )
    second_row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=second.id,
        chart_number=1,
        weight=0.5,
        comment="черновик 2",
    )
    db.add(first_row)
    db.add(second_row)
    db.commit()
    db.refresh(first_row)
    db.refresh(second_row)
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(first_row.id), str(second_row.id)],
            "chart_number": ["2", "4"],
            "weight": ["0.2", "0.8"],
            "comment": ["первая", "вторая"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.refresh(first_row)
    db.refresh(second_row)
    assert first_row.chart_number == 2
    assert first_row.weight == 0.2
    assert first_row.comment == "первая"
    assert second_row.chart_number == 4
    assert second_row.weight == 0.8
    assert second_row.comment == "вторая"


def test_session_recommendation_update_rejects_bad_weight(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=1,
        weight=0.5,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(row.id)],
            "chart_number": ["1"],
            "weight": ["2"],
            "comment": [""],
        },
    )
    assert response.status_code == 400
    assert "от 0 до 1" in response.text
    db.refresh(row)
    assert row.weight == 0.5


def _active_recommendation(db: Session, name: str) -> Recommendation:
    row = Recommendation(
        name=name,
        slug=f"{name}-{random_lower_string()}",
        text="Текст рекомендации.",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def test_add_recommendation_saves_pending_edits(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    other = _active_recommendation(db, "Тихий вход")
    row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
        comment="черновик",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={
            "catalog_id": str(other.id),
            "recommendation_id": [str(row.id)],
            "chart_number": ["1"],
            "weight": ["0.5"],
            "comment": ["новое объяснение"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.refresh(row)
    assert row.comment == "новое объяснение"
    assert row.chart_number == 1
    assert row.weight == 0.5
    added = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.recommendation_id == other.id
        )
    ).one()
    assert added.session_id == session_row.id
    assert added.user_id == user.id
    assert added.comment is None
    assert added.chart_number == 0
    assert added.weight == 1.0


def test_add_recommendation_error_still_saves_edits(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, user = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
        comment="черновик",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={
            "recommendation_id": [str(row.id)],
            "chart_number": ["2"],
            "weight": ["0.4"],
            "comment": ["новое объяснение"],
        },
    )
    assert response.status_code == 400
    assert "Выберите рекомендацию" in response.text
    assert "новое объяснение" in response.text
    db.refresh(row)
    assert row.comment == "новое объяснение"
    assert row.chart_number == 2
    assert row.weight == 0.4
    assignments = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.session_id == session_row.id
        )
    ).all()
    assert len(assignments) == 1


def test_delete_recommendation_saves_other_edits(
    client: TestClient, db: Session
) -> None:
    session_row, first, user = _session_with_recommendation_catalog(db)
    second = _active_recommendation(db, "Тишина")
    first_row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=first.id,
        chart_number=0,
        weight=1.0,
        comment="черновик 1",
    )
    second_row = SessionRecommendation(
        user_id=user.id,
        session_id=session_row.id,
        recommendation_id=second.id,
        chart_number=1,
        weight=0.5,
        comment="черновик 2",
    )
    db.add(first_row)
    db.add(second_row)
    db.commit()
    db.refresh(first_row)
    db.refresh(second_row)
    first_id = first_row.id
    second_id = second_row.id
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations/{first_id}/delete",
        data={
            "recommendation_id": [str(first_id), str(second_id)],
            "chart_number": ["0", "2"],
            "weight": ["1", "0.3"],
            "comment": ["уйдёт", "останется"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.expire_all()
    assert db.get(SessionRecommendation, first_id) is None
    kept = db.get(SessionRecommendation, second_id)
    assert kept is not None
    assert kept.comment == "останется"
    assert kept.chart_number == 2
    assert kept.weight == 0.3


def test_add_recommendation_forged_edit_is_forbidden(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, author = _session_with_recommendation_catalog(db)
    row = SessionRecommendation(
        user_id=author.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_expert(client, db)
    response = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={
            "recommendation_id": [str(row.id)],
            "chart_number": ["2"],
            "weight": ["0.5"],
            "comment": ["чужое изменение"],
        },
        follow_redirects=False,
    )
    assert response.status_code == 403
    db.expire_all()
    kept = db.get(SessionRecommendation, row.id)
    assert kept is not None
    assert kept.comment is None
    assert kept.chart_number == 0
    assignments = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.session_id == session_row.id
        )
    ).all()
    assert len(assignments) == 1


def _login_admin(client: TestClient, db: Session) -> User:
    password = f"Adm1n-{random_lower_string()[:8]}"
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"admin-{random_lower_string()}@example.com",
            password=password,
            group=UserGroup.ADMIN,
        ),
    )
    post(client, "/login", data={"email": user.email, "password": password})
    return user


def _login_expert(client: TestClient, db: Session) -> User:
    password = f"Exp1-{random_lower_string()[:8]}"
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"expert-{random_lower_string()}@example.com",
            password=password,
            group=UserGroup.EXPERT,
        ),
    )
    post(client, "/login", data={"email": user.email, "password": password})
    return user


def _login_moderator(client: TestClient, db: Session) -> User:
    password = f"Mod1-{random_lower_string()[:8]}"
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"moderator-{random_lower_string()}@example.com",
            password=password,
            group=UserGroup.MODERATOR,
        ),
    )
    post(client, "/login", data={"email": user.email, "password": password})
    return user


def _login_auditor(client: TestClient, db: Session) -> User:
    password = f"Aud1-{random_lower_string()[:8]}"
    user = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"auditor-{random_lower_string()}@example.com",
            password=password,
            group=UserGroup.AUDITOR,
        ),
    )
    post(client, "/login", data={"email": user.email, "password": password})
    return user


def test_auditor_reads_admin_pages_and_cannot_write(
    client: TestClient, db: Session
) -> None:
    expert = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"auditor-expert-{random_lower_string()}@example.com",
            password=f"Pass1-{random_lower_string()[:8]}",
            group=UserGroup.EXPERT,
        ),
    )
    owner = Owner(name="Владелец аудита")
    dog = Dog(name="Rex Auditor", status="unknown")
    survey = Survey(name="Анкета аудита", slug=f"audit-{random_lower_string()}")
    scale = Scale(
        name="Шкала аудита", type="integer", config={"min_value": 0, "max_value": 4}
    )
    visible = Recommendation(
        name="Чужая рекомендация",
        slug=f"audit-visible-{random_lower_string()}",
        text="Текст.",
        status=RecommendationStatus.ACTIVE,
    )
    canceled = Recommendation(
        name="Отклонённая для аудита",
        slug=f"audit-canceled-{random_lower_string()}",
        text="Текст.",
        status=RecommendationStatus.CANCELED,
    )
    db.add(owner)
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.add(visible)
    db.add(canceled)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    db.refresh(visible)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="finished",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    db.add(
        SessionRecommendation(
            user_id=expert.id,
            session_id=session_row.id,
            recommendation_id=visible.id,
            chart_number=0,
            weight=1.0,
        )
    )
    db.commit()

    auditor = _login_auditor(client, db)
    for path in (
        "/dogs",
        f"/dogs/{dog.id}",
        "/surveys",
        "/scales",
        "/users",
        "/sessions",
        f"/sessions/{session_row.id}",
        "/recommendations",
        "/stats",
    ):
        assert client.get(path).status_code == 200, path
    for path in ("/owners", "/dictionaries", "/answer-events", "/recommendations/new"):
        assert client.get(path, follow_redirects=False).status_code == 403, path

    home = client.get("/")
    for path in ("/dogs", "/surveys", "/scales", "/users", "/stats"):
        assert f'href="{path}"' in home.text
    assert 'href="/owners"' not in home.text
    assert 'href="/dictionaries"' not in home.text

    dog_page = client.get(f"/dogs/{dog.id}")
    assert "Сохранить" not in dog_page.text
    assert "Rex Auditor" in dog_page.text
    users_page = client.get("/users")
    assert "Создать" not in users_page.text
    user_page = client.get(f"/users/{auditor.id}")
    assert "Сохранить" not in user_page.text
    assert 'type="password"' not in user_page.text
    recommendations = client.get("/recommendations")
    assert "Создать" not in recommendations.text
    assert "Отклонённая для аудита" in recommendations.text
    assert "Статус" in recommendations.text
    session_page = client.get(f"/sessions/{session_row.id}")
    assert "Чужая рекомендация" in session_page.text
    assert "Добавить" not in session_page.text
    assert "Удалить" not in session_page.text
    assert "Сохранить" not in session_page.text
    stats = client.get("/stats")
    assert "Опубликовать" not in stats.text

    users_before = len(db.exec(select(User)).all())
    recommendations_before = len(db.exec(select(Recommendation)).all())
    assignments_before = len(db.exec(select(SessionRecommendation)).all())
    blocked = (
        (
            f"/dogs/{dog.id}",
            {"name": "Переименована", "status": "shelter"},
        ),
        (
            "/users/new",
            {
                "email": f"blocked-{random_lower_string()}@example.com",
                "password": "Blocked-1",
                "full_name": "Не должен создаться",
                "group": UserGroup.EXPERT,
            },
        ),
        (
            "/recommendations/new",
            {"name": "Новая от аудитора", "description": "Нельзя", "group": "other"},
        ),
        (
            f"/sessions/{session_row.id}/recommendations",
            {"catalog_id": str(visible.id)},
        ),
        (f"/sessions/{session_row.id}/summary", {"model": ""}),
        (f"/dogs/{dog.id}/ask", {"question": "Как собака?"}),
    )
    for path, data in blocked:
        response = post(client, path, data=data, follow_redirects=False)
        assert response.status_code == 403, path

    db.refresh(dog)
    assert dog.name == "Rex Auditor"
    assert len(db.exec(select(User)).all()) == users_before
    assert len(db.exec(select(Recommendation)).all()) == recommendations_before
    assert len(db.exec(select(SessionRecommendation)).all()) == assignments_before


def test_moderator_sessions_hide_evaluation_count(
    client: TestClient, db: Session
) -> None:
    experts = [
        crud.create_user(
            session=db,
            user_create=UserCreate(
                email=f"rater-{random_lower_string()}@example.com",
                password=f"Pass1-{random_lower_string()[:8]}",
                group=UserGroup.EXPERT,
            ),
        )
        for _ in range(2)
    ]
    admin = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"rater-admin-{random_lower_string()}@example.com",
            password=f"Pass1-{random_lower_string()[:8]}",
            group=UserGroup.ADMIN,
        ),
    )
    session_owner = Owner(name="Владелец оценок")
    dog = Dog(name="Rex Expert Counts")
    survey = Survey(
        name="C-BARQ Expert Counts",
        slug=f"cbarq-expert-counts-{random_lower_string()}",
    )
    recommendation = Recommendation(
        name="Оценка",
        slug=f"expert-count-{random_lower_string()}",
        text="Текст.",
    )
    db.add(session_owner)
    db.add(dog)
    db.add(survey)
    db.add(recommendation)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(recommendation)
    version = SurveyVersion(
        survey_id=survey.id, version_num=1, description=survey.description
    )
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=session_owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    for user in (*experts, admin):
        db.add(
            SessionRecommendation(
                user_id=user.id,
                session_id=session_row.id,
                recommendation_id=recommendation.id,
                chart_number=0,
                weight=1.0,
            )
        )
    db.commit()

    _login_moderator(client, db)
    moderator_page = client.get("/sessions", params={"filled": "0"})
    assert moderator_page.status_code == 200
    assert "Rex Expert Counts" in moderator_page.text
    assert "Оценили" not in moderator_page.text
    assert "<th>Кластер</th>" not in moderator_page.text

    _login_expert(client, db)
    expert_page = client.get("/sessions", params={"filled": "0"})
    assert expert_page.status_code == 200
    assert "Rex Expert Counts" in expert_page.text
    assert "Оценили" not in expert_page.text
    assert "<th>Кластер</th>" not in expert_page.text


def test_expert_access_matrix(client: TestClient, db: Session) -> None:
    dog = Dog(name="Собака эксперта", status="unknown")
    db.add(dog)
    db.commit()
    db.refresh(dog)
    _login_expert(client, db)
    for path in ("/sessions", "/recommendations", "/dogs", f"/dogs/{dog.id}"):
        assert client.get(path).status_code == 200, path
    for path in (
        "/surveys",
        "/scales",
        "/users",
        "/dictionaries",
        "/answer-events",
        "/owners",
        "/stats",
    ):
        assert client.get(path, follow_redirects=False).status_code == 403

    home = client.get("/")
    assert 'href="/stats"' not in home.text
    assert 'href="/surveys"' not in home.text
    assert 'href="/scales"' not in home.text
    assert 'href="/sessions?mine=no"' in home.text
    assert 'href="/recommendations"' in home.text
    assert 'href="/dogs"' in home.text
    assert 'href="/users"' not in home.text
    assert "navbar-toggler" in home.text
    assert 'id="admin-nav"' in home.text
    assert "экспертный контур Hvostun.pro для разметки данных" in home.text
    assert "Как размечать — по шагам" in home.text
    assert "Ваша задача:" in home.text
    assert "Сначала сводка, потом детали" in home.text
    assert "Назначьте рекомендации" in home.text
    assert "ровно две из них с важностью" in home.text
    assert "Начать разметку" in home.text
    blocked = post(
        client,
        f"/dogs/{dog.id}",
        data={"name": "Нельзя", "status": "shelter"},
        follow_redirects=False,
    )
    assert blocked.status_code == 403
    db.refresh(dog)
    assert dog.name == "Собака эксперта"
    assert "Сводка" in home.text
    assert "Рассказ для эксперта" in home.text
    assert "Баллы доменов — от 0 до 10" in home.text
    assert "черновик от GigaChat" in home.text
    assert 'href="https://hvostun.com"' in home.text


def test_moderator_cannot_open_surveys_and_scales(
    client: TestClient, db: Session
) -> None:
    survey = Survey(name="Скрытая анкета", slug=f"hidden-{random_lower_string()}")
    scale = Scale(
        name="Скрытая шкала", type="integer", config={"min_value": 0, "max_value": 4}
    )
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(survey)
    db.refresh(scale)
    _login_moderator(client, db)
    for path in (
        "/surveys",
        "/scales",
        f"/surveys/{survey.id}",
        f"/scales/{scale.id}",
    ):
        assert client.get(path, follow_redirects=False).status_code == 403
    home = client.get("/")
    assert 'href="/surveys"' not in home.text
    assert 'href="/scales"' not in home.text
    assert 'href="/sessions?mine=no"' in home.text
    assert 'href="/dogs"' in home.text
    assert 'href="/stats"' in home.text
    assert "recommendations?status=" in home.text


def test_admin_access_matrix(client: TestClient, db: Session) -> None:
    _login_admin(client, db)
    for path in (
        "/dogs",
        "/surveys",
        "/scales",
        "/sessions",
        "/recommendations",
        "/users",
        "/stats",
    ):
        assert client.get(path).status_code == 200
    for path in ("/dictionaries", "/answer-events", "/owners"):
        assert client.get(path, follow_redirects=False).status_code == 403

    home = client.get("/")
    for path in (
        "/dogs",
        "/surveys",
        "/scales",
        "/sessions?mine=no",
        "/recommendations",
        "/users",
        "/stats",
    ):
        assert f'href="{path}"' in home.text
    assert 'href="/dictionaries"' not in home.text
    assert 'href="/answer-events"' not in home.text
    assert 'href="/owners"' not in home.text


def test_html_pages_respond_ok(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).one()
    owner = Owner(name="Владелец страниц")
    dog = Dog(name="Страницы", history="Собака жила у владельца.")
    survey = Survey(name="Анкета страниц", slug=f"pages-{random_lower_string()}")
    scale = Scale(
        name="Шкала страниц",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    recommendation = Recommendation(
        name="Рекомендация страниц",
        slug=f"pages-rec-{random_lower_string()}",
        text="",
        status=RecommendationStatus.ACTIVE,
    )
    dictionary = Dictionary(
        key=f"pages-{random_lower_string()}",
        value={"a": "А"},
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(owner)
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.add(recommendation)
    db.add(dictionary)
    db.commit()
    db.refresh(owner)
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    db.refresh(recommendation)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    session_row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="finished",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)

    _login_superuser(client)
    pages = [
        "/login",
        "/",
        "/dogs",
        f"/dogs/{dog.id}",
        "/surveys",
        f"/surveys/{survey.id}",
        "/scales",
        f"/scales/{scale.id}",
        "/sessions",
        f"/sessions/{session_row.id}",
        f"/sessions/{session_row.id}?view=domains",
        f"/sessions/{session_row.id}?view=flat",
        f"/sessions/{session_row.id}?view=summary",
        "/recommendations",
        "/recommendations/new",
        f"/recommendations/{recommendation.id}",
        "/users",
        "/users/new",
        f"/users/{user.id}",
        "/dictionaries",
        "/dictionaries/new",
        f"/dictionaries/{dictionary.key}",
        "/answer-events",
        "/owners",
        "/stats",
        "/permissions",
    ]
    for path in pages:
        response = client.get(path)
        assert response.status_code in {200, 201}, path


def _set_recommendation_categories(db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).one()
    categories = {"Fear_Anxiety": "Страх и тревожность", "other": "Другое"}
    row = db.get(Dictionary, RECOMMENDATIONS_CATEGORIES_KEY)
    if row is None:
        db.add(
            Dictionary(
                key=RECOMMENDATIONS_CATEGORIES_KEY,
                value=categories,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    else:
        row.value = categories
        db.add(row)
    db.commit()


def test_admin_can_create_and_edit_recommendation(
    client: TestClient, db: Session
) -> None:
    _set_recommendation_categories(db)
    _login_admin(client, db)
    listing = client.get("/recommendations")
    assert listing.status_code == 200
    assert 'href="/recommendations/new"' in listing.text
    form = client.get("/recommendations/new")
    assert form.status_code == 200
    assert "Новая рекомендация" in form.text
    assert 'name="name"' in form.text
    assert 'name="description"' in form.text
    assert 'name="slug"' not in form.text
    assert 'name="text"' not in form.text
    assert 'name="group"' in form.text
    assert ">Категория<" in form.text
    assert "Страх и тревожность" in form.text
    assert 'value="Excitability"' not in form.text
    assert 'name="status"' not in form.text
    forged_slug = f"rec-{random_lower_string()}"
    created = post(
        client,
        "/recommendations/new",
        data={
            "name": "Прогулка",
            "slug": forged_slug,
            "text": "Выходите дважды в день",
            "description": "Коротко",
            "group": "Fear_Anxiety",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    row = db.get(
        Recommendation, uuid.UUID(created.headers["location"].rsplit("/", 1)[-1])
    )
    assert row is not None
    assert created.headers["location"] == f"/recommendations/{row.id}"
    assert row.name == "Прогулка"
    assert row.text == ""
    assert row.description == "Коротко"
    assert row.slug != forged_slug
    assert row.group == "Fear_Anxiety"
    assert row.status == RecommendationStatus.DRAFT
    page = client.get(f"/recommendations/{row.id}")
    assert page.status_code == 200
    assert "Сохранить" in page.text
    assert 'name="slug"' in page.text
    assert 'name="text"' in page.text
    assert 'name="group"' in page.text
    assert ">Категория<" in page.text
    updated = post(
        client,
        f"/recommendations/{row.id}",
        data={
            "name": "Длинная прогулка",
            "slug": row.slug,
            "text": "Выходите трижды в день",
            "description": "",
            "group": "other",
        },
        follow_redirects=False,
    )
    assert updated.status_code == 303
    db.refresh(row)
    assert row.name == "Длинная прогулка"
    assert row.description is None
    assert row.text == "Выходите трижды в день"
    assert row.group == "other"
    missing = post(
        client,
        "/recommendations/new",
        data={"name": "", "description": ""},
    )
    assert missing.status_code == 400
    assert "Название и описание обязательны" in missing.text
    unknown_group = post(
        client,
        "/recommendations/new",
        data={
            "name": "Без категории",
            "description": "Текст",
            "group": "nope",
        },
    )
    assert unknown_group.status_code == 400
    assert "Неизвестная категория" in unknown_group.text


def test_expert_can_view_recommendations_but_cannot_edit(
    client: TestClient, db: Session
) -> None:
    _set_recommendation_categories(db)
    row = Recommendation(
        name="Closed",
        slug=f"closed-{random_lower_string()}",
        text="Text for experts",
        description="Short note",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    _login_expert(client, db)
    listing = client.get("/recommendations")
    assert listing.status_code == 200
    assert "Closed" in listing.text
    assert "Text for experts" not in listing.text
    assert "Short note" in listing.text
    assert "Другое" in listing.text
    assert listing.text.index("<th>Категория</th>") < listing.text.index(
        "<th>Название</th>"
    )
    assert "Описание" in listing.text
    assert "<th>Текст</th>" not in listing.text
    assert 'name="group"' in listing.text
    assert 'name="status"' not in listing.text
    assert f'<a href="/recommendations/{row.id}">Closed</a>' in listing.text
    assert 'name="name"' not in listing.text
    assert 'name="description"' not in listing.text
    assert 'name="text"' not in listing.text
    assert ">Группа<" not in listing.text
    assert 'href="/recommendations/new"' in listing.text
    assert row.slug not in listing.text
    detail = client.get(f"/recommendations/{row.id}")
    assert detail.status_code == 200
    assert "Closed" in detail.text
    assert "Text for experts" not in detail.text
    assert "Short note" in detail.text
    assert ">Текст<" not in detail.text
    assert ">Группа<" not in detail.text
    assert "Сохранить" not in detail.text
    assert "Создать" not in detail.text
    assert "видна всем" in detail.text
    assert 'name="status"' not in detail.text
    assert row.slug not in detail.text
    form = client.get("/recommendations/new")
    assert form.status_code == 200
    assert 'name="status"' not in form.text
    assert 'name="slug"' not in form.text
    assert 'name="text"' not in form.text
    assert 'name="group"' in form.text
    assert ">Категория<" in form.text
    assert "Страх и тревожность" in form.text
    assert 'name="name"' in form.text
    assert 'name="description"' in form.text
    slug = f"expert-rec-{random_lower_string()}"
    created = post(
        client,
        "/recommendations/new",
        data={
            "name": "Предложение эксперта",
            "slug": slug,
            "text": "Текст предложения",
            "description": "Коротко от эксперта",
            "group": "Fear_Anxiety",
            "status": "active",
        },
        follow_redirects=False,
    )
    assert created.status_code == 303
    created_row = db.get(
        Recommendation, uuid.UUID(created.headers["location"].rsplit("/", 1)[-1])
    )
    assert created_row is not None
    assert created.headers["location"] == f"/recommendations/{created_row.id}"
    assert created_row.status == RecommendationStatus.DRAFT
    assert created_row.text == ""
    assert created_row.slug != slug
    assert created_row.group == "Fear_Anxiety"
    created_detail = client.get(f"/recommendations/{created_row.id}")
    assert created_detail.status_code == 200
    assert "Предложение эксперта" in created_detail.text
    assert "Коротко от эксперта" in created_detail.text
    assert "на модерацию" in created_detail.text
    assert 'name="status"' not in created_detail.text
    assert "Сохранить" not in created_detail.text
    hidden_list = client.get("/recommendations")
    assert "Предложение эксперта" not in hidden_list.text
    response = post(
        client,
        f"/recommendations/{row.id}",
        data={
            "name": "Changed",
            "slug": row.slug,
            "text": "Changed",
            "description": "",
            "group": "other",
        },
    )
    assert response.status_code == 403
    db.refresh(row)
    assert row.name == "Closed"
    forged = post(
        client,
        f"/recommendations/{created_row.id}",
        data={
            "name": "Подмена",
            "slug": slug,
            "text": "Другой текст",
            "description": "Другое описание",
            "group": "other",
            "status": "active",
        },
    )
    assert forged.status_code == 403
    db.refresh(created_row)
    assert created_row.name == "Предложение эксперта"
    assert created_row.status == RecommendationStatus.DRAFT


def test_recommendations_list_filters_by_category(
    client: TestClient, db: Session
) -> None:
    _set_recommendation_categories(db)
    fear = Recommendation(
        name=f"Яблоко {random_lower_string()}",
        slug=f"fear-{random_lower_string()}",
        text="Длинный текст страха",
        description="Коротко про страх",
        group="Fear_Anxiety",
        status=RecommendationStatus.ACTIVE,
    )
    other = Recommendation(
        name=f"Прогулка {random_lower_string()}",
        slug=f"other-{random_lower_string()}",
        text="Длинный текст прогулки",
        description="Коротко про прогулку",
        group="other",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(fear)
    db.add(other)
    db.commit()
    _login_expert(client, db)
    fear_only = client.get("/recommendations", params={"group": "Fear_Anxiety"})
    assert fear_only.status_code == 200
    assert fear.name in fear_only.text
    assert "Страх и тревожность" in fear_only.text
    assert other.name not in fear_only.text
    assert "Длинный текст страха" not in fear_only.text
    assert 'value="Fear_Anxiety" selected' in fear_only.text
    assert "<th>Текст</th>" not in fear_only.text
    unknown = client.get("/recommendations", params={"group": "nope"})
    assert fear.name in unknown.text
    assert other.name in unknown.text
    assert 'value="Fear_Anxiety" selected' not in unknown.text


def test_moderator_edits_recommendation_and_list_shows_status(
    client: TestClient, db: Session
) -> None:
    _set_recommendation_categories(db)
    draft = Recommendation(
        name="Черновик модерации",
        slug=f"draft-{random_lower_string()}",
        text="Старый текст",
        description="Заметка",
        status=RecommendationStatus.DRAFT,
    )
    visible = Recommendation(
        name="Уже видна",
        slug=f"visible-{random_lower_string()}",
        text="Общий текст",
        status=RecommendationStatus.ACTIVE,
    )
    canceled = Recommendation(
        name="Отклоненная карточка",
        slug=f"canceled-{random_lower_string()}",
        text="Скрытый текст",
        status=RecommendationStatus.CANCELED,
    )
    db.add(draft)
    db.add(visible)
    db.add(canceled)
    db.commit()
    db.refresh(draft)

    _login_moderator(client, db)
    listing = client.get("/recommendations")
    assert listing.status_code == 200
    assert "Статус" in listing.text
    assert "на модерацию" in listing.text
    assert "видна всем" in listing.text
    assert "Отклоненная карточка" in listing.text
    assert "отклонена" in listing.text
    assert 'name="status"' in listing.text
    assert 'name="name"' not in listing.text
    assert 'name="description"' not in listing.text
    assert 'name="text"' not in listing.text
    only_draft = client.get("/recommendations", params={"status": "draft"})
    assert "Черновик модерации" in only_draft.text
    assert "Уже видна" not in only_draft.text
    assert 'value="draft" selected' in only_draft.text
    only_active = client.get("/recommendations", params={"status": "active"})
    assert "Уже видна" in only_active.text
    assert "Черновик модерации" not in only_active.text
    assert "Отклоненная карточка" not in only_active.text
    only_canceled = client.get("/recommendations", params={"status": "canceled"})
    assert "Отклоненная карточка" in only_canceled.text
    assert "Черновик модерации" not in only_canceled.text
    assert "Уже видна" not in only_canceled.text
    assert 'value="canceled" selected' in only_canceled.text
    assert 'href="/recommendations/new"' in listing.text
    create_form = client.get("/recommendations/new")
    assert create_form.status_code == 200
    assert 'name="status"' in create_form.text
    assert 'value="draft" selected' in create_form.text
    assert 'name="slug"' not in create_form.text
    assert 'name="text"' not in create_form.text
    assert 'name="group"' in create_form.text
    assert ">Категория<" in create_form.text
    assert "Страх и тревожность" in create_form.text
    moderator_created = post(
        client,
        "/recommendations/new",
        data={
            "name": "Сразу видна",
            "description": "Модератор выбрал статус",
            "status": "active",
            "slug": "forged-on-create",
            "text": "Не сохранять",
            "group": "Fear_Anxiety",
        },
        follow_redirects=False,
    )
    assert moderator_created.status_code == 303
    moderator_row = db.get(
        Recommendation,
        uuid.UUID(moderator_created.headers["location"].rsplit("/", 1)[-1]),
    )
    assert moderator_row is not None
    assert moderator_row.status == RecommendationStatus.ACTIVE
    assert moderator_row.text == ""
    assert moderator_row.slug != "forged-on-create"
    assert moderator_row.group == "Fear_Anxiety"
    unknown_status = post(
        client,
        "/recommendations/new",
        data={
            "name": "Плохой статус",
            "description": "Не сохранится",
            "status": "nope",
        },
    )
    assert unknown_status.status_code == 400
    assert "Неизвестный статус" in unknown_status.text
    pending_rows = re.findall(
        r'<tr class="recommendation-pending">.*?</tr>', listing.text, re.S
    )
    draft_row = next((row for row in pending_rows if "Черновик модерации" in row), None)
    assert draft_row is not None
    assert "на модерацию" in draft_row

    page = client.get(f"/recommendations/{draft.id}")
    assert page.status_code == 200
    assert "Сохранить" in page.text
    assert 'name="text"' not in page.text
    assert ">Текст<" not in page.text
    assert 'name="description"' in page.text
    assert 'name="status"' in page.text
    assert 'name="name"' not in page.text
    assert 'name="slug"' not in page.text
    assert 'name="group"' in page.text
    assert ">Категория<" in page.text
    assert ">Код<" not in page.text
    assert ">Группа<" not in page.text
    assert draft.slug not in page.text
    updated = post(
        client,
        f"/recommendations/{draft.id}",
        data={
            "name": "Подмена названия",
            "slug": "forged-slug",
            "text": "Новый текст модератора",
            "description": "Новое описание",
            "group": "Fear_Anxiety",
            "status": "active",
        },
        follow_redirects=False,
    )
    assert updated.status_code == 303
    db.refresh(draft)
    assert draft.name == "Черновик модерации"
    assert draft.slug != "forged-slug"
    assert draft.description == "Новое описание"
    assert draft.text == "Старый текст"
    assert draft.group == "Fear_Anxiety"
    assert draft.status == RecommendationStatus.ACTIVE

    hidden = client.get(f"/recommendations/{canceled.id}")
    assert hidden.status_code == 200
    restored = post(
        client,
        f"/recommendations/{canceled.id}",
        data={"text": "Скрытый текст", "status": "canceled"},
        follow_redirects=False,
    )
    assert restored.status_code == 303

    _login_expert(client, db)
    expert_list = client.get("/recommendations")
    assert "Уже видна" in expert_list.text
    assert "Отклоненная карточка" not in expert_list.text
    fresh_draft = Recommendation(
        name="Ещё на модерации",
        slug=f"fresh-draft-{random_lower_string()}",
        text="Не для каталога",
        status=RecommendationStatus.DRAFT,
    )
    db.add(fresh_draft)
    db.commit()
    db.refresh(fresh_draft)
    expert_list = client.get("/recommendations")
    assert "Ещё на модерации" not in expert_list.text
    draft_page = client.get(f"/recommendations/{fresh_draft.id}")
    assert draft_page.status_code == 200
    assert "на модерацию" in draft_page.text
    assert 'name="status"' not in draft_page.text
    assert "Сохранить" not in draft_page.text
    assert (
        client.get(
            f"/recommendations/{canceled.id}", follow_redirects=False
        ).status_code
        == 404
    )


def test_moderator_nav_badge_counts_new_recommendations(
    client: TestClient, db: Session
) -> None:
    drafts = db.exec(
        select(Recommendation).where(
            Recommendation.status == RecommendationStatus.DRAFT
        )
    ).all()
    for row in drafts:
        row.status = RecommendationStatus.ACTIVE
    db.commit()
    _login_moderator(client, db)
    empty = client.get("/")
    assert empty.status_code == 200
    assert "text-bg-danger" not in empty.text
    assert 'href="/recommendations?status=active"' in empty.text
    visible = client.get("/recommendations?status=active")
    assert 'value="active" selected' in visible.text

    db.add(
        Recommendation(
            name="Новая для бейджа",
            slug=f"badge-{random_lower_string()}",
            text="Ждёт модератора",
            status=RecommendationStatus.DRAFT,
        )
    )
    db.commit()
    page = client.get("/sessions")
    assert re.search(
        r'href="/recommendations\?status=draft"\s*>\s*Рекомендации\s*'
        r'<span class="badge text-bg-danger">1</span>',
        page.text,
    )
    pending = client.get("/recommendations?status=draft")
    assert 'value="draft" selected' in pending.text
    assert "Новая для бейджа" in pending.text

    _login_expert(client, db)
    assert "text-bg-danger" not in client.get("/").text
    _login_admin(client, db)
    assert "text-bg-danger" not in client.get("/recommendations").text


def test_scales_page_visible_to_logged_in_user(client: TestClient, db: Session) -> None:
    scale = Scale(
        name="Частота лая",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(scale)
    db.commit()
    db.refresh(scale)
    _login_superuser(client)
    page = client.get("/scales")
    assert page.status_code == 200
    assert "Шкалы" in page.text
    assert "Частота лая" in page.text
    detail = client.get(f"/scales/{scale.id}")
    assert detail.status_code == 200
    assert "Сохранить" in detail.text


def test_scale_update_forbidden_for_expert(client: TestClient, db: Session) -> None:
    scale = Scale(
        name="Expert scale",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(scale)
    db.commit()
    db.refresh(scale)
    _login_expert(client, db)
    response = post(
        client,
        f"/scales/{scale.id}",
        data={
            "name": "Changed",
            "type": "integer",
            "description": "",
            "config": "",
        },
    )
    assert response.status_code == 403


def test_scale_update_allowed_for_admin(client: TestClient, db: Session) -> None:
    scale = Scale(
        name="Admin scale",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(scale)
    db.commit()
    db.refresh(scale)
    _login_admin(client, db)
    page = client.get(f"/scales/{scale.id}")
    assert page.status_code == 200
    assert "Сохранить" in page.text
    response = post(
        client,
        f"/scales/{scale.id}",
        data={
            "name": "Updated scale",
            "type": "integer",
            "description": "после правки",
            "config": '{"min_value": 0, "max_value": 5}',
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    db.refresh(scale)
    assert scale.name == "Updated scale"
    assert scale.description == "после правки"
    assert scale.config == {"min_value": 0, "max_value": 5}


def test_dictionaries_page_lists_and_opens_row(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    key = f"ns::{random_lower_string()}"
    db.add(
        Dictionary(
            key=key,
            value={"female": "сука"},
            created_by=user.id,
            updated_by=user.id,
        )
    )
    db.commit()
    _login_superuser(client)
    page = client.get("/dictionaries")
    assert page.status_code == 200
    assert "Справочники" in page.text
    assert key in page.text
    assert f"/dictionaries/{key}" in page.text
    assert 'href="/dictionaries/new"' in page.text
    detail = client.get(f"/dictionaries/{key}")
    assert detail.status_code == 200
    assert key in detail.text
    assert "сука" in detail.text
    assert "Сохранить" in detail.text


def test_dictionary_can_be_created(client: TestClient, db: Session) -> None:
    _login_superuser(client)
    form = client.get("/dictionaries/new")
    assert form.status_code == 200
    assert "Новый справочник" in form.text
    assert "Создать" in form.text
    key = f"ns::{random_lower_string()}"
    response = post(
        client,
        "/dictionaries/new",
        data={"key": key, "value": '["GigaChat-2-Pro", "GigaChat"]'},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/dictionaries/{key}"
    row = db.get(Dictionary, key)
    assert row is not None
    assert row.value == ["GigaChat-2-Pro", "GigaChat"]
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    assert row.created_by == user.id
    assert row.updated_by == user.id


def test_dictionary_create_rejects_duplicate_and_invalid_json(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    key = f"ns::{random_lower_string()}"
    db.add(
        Dictionary(
            key=key,
            value={},
            created_by=user.id,
            updated_by=user.id,
        )
    )
    db.commit()
    _login_superuser(client)
    duplicate = post(
        client,
        "/dictionaries/new",
        data={"key": key, "value": "{}"},
    )
    assert duplicate.status_code == 400
    assert "уже есть" in duplicate.text
    invalid = post(
        client,
        "/dictionaries/new",
        data={"key": f"new::{random_lower_string()}", "value": "{not json"},
    )
    assert invalid.status_code == 400
    assert "Некорректный JSON" in invalid.text
    bad_key = post(
        client,
        "/dictionaries/new",
        data={"key": "bad key", "value": "{}"},
    )
    assert bad_key.status_code == 400
    assert "Ключ" in bad_key.text


def test_dictionary_can_be_updated(client: TestClient, db: Session) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    key = f"ref-{random_lower_string()}"
    row = Dictionary(
        key=key,
        value={"home": "дом"},
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(row)
    db.commit()
    _login_superuser(client)
    response = post(
        client,
        f"/dictionaries/{key}",
        data={"value": '{"home": "дома", "shelter": "приют"}'},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/dictionaries/{key}"
    db.refresh(row)
    assert row.value == {"home": "дома", "shelter": "приют"}
    assert row.updated_by == user.id


def test_dictionary_update_rejects_invalid_json(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    key = f"ref-{random_lower_string()}"
    row = Dictionary(
        key=key,
        value={"ok": True},
        created_by=user.id,
        updated_by=user.id,
    )
    db.add(row)
    db.commit()
    _login_superuser(client)
    response = post(
        client,
        f"/dictionaries/{key}",
        data={"value": "{not json"},
    )
    assert response.status_code == 400
    assert "Некорректный JSON" in response.text
    db.refresh(row)
    assert row.value == {"ok": True}


def test_survey_detail_sorts_questions_by_display_num(
    client: TestClient, db: Session
) -> None:
    survey = Survey(name="Display order", slug=f"display-order-{random_lower_string()}")
    scale = Scale(name="Балл", type="integer", config={"min_value": 0, "max_value": 4})
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    later = Question(text="Показывается вторым", scale_id=scale.id)
    earlier = Question(text="Показывается первым", scale_id=scale.id)
    db.add(version)
    db.add(later)
    db.add(earlier)
    db.commit()
    db.refresh(version)
    db.refresh(later)
    db.refresh(earlier)
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=later.id,
            order_num=1,
            display_num=2,
        )
    )
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=earlier.id,
            order_num=2,
            display_num=1,
        )
    )
    db.commit()
    _login_superuser(client)
    listing = client.get("/surveys")
    assert listing.status_code == 200
    assert "Display order" in listing.text
    assert survey.slug not in listing.text
    assert ">Код<" not in listing.text
    page = client.get(f"/surveys/{survey.id}")
    assert page.status_code == 200
    assert survey.slug not in page.text
    assert "версия 1" in page.text
    assert page.text.index("Показывается первым") < page.text.index(
        "Показывается вторым"
    )
    assert "Номер ↑" in page.text
    by_order = client.get(f"/surveys/{survey.id}?sort=order")
    assert by_order.status_code == 200
    assert "Порядок ↑" in by_order.text
    assert by_order.text.index("Показывается вторым") < by_order.text.index(
        "Показывается первым"
    )
    by_order_desc = client.get(f"/surveys/{survey.id}?sort=-order")
    assert "Порядок ↓" in by_order_desc.text
    assert by_order_desc.text.index("Показывается первым") < by_order_desc.text.index(
        "Показывается вторым"
    )
    by_display_desc = client.get(f"/surveys/{survey.id}?sort=-display")
    assert "Номер ↓" in by_display_desc.text
    assert by_display_desc.text.index(
        "Показывается вторым"
    ) < by_display_desc.text.index("Показывается первым")
    saved = client.post(
        f"/surveys/{survey.id}",
        data={
            "csrf_token": client.cookies[CSRF_COOKIE_NAME],
            "question_id": [str(later.id), str(earlier.id)],
            "display_num": ["2", "1"],
            "group": ["other", "other"],
            "sort": "order",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert saved.headers["location"].endswith("?sort=order")


def test_admin_can_edit_survey_question_layout(client: TestClient, db: Session) -> None:
    survey = Survey(name="Editable survey", slug=f"editable-{random_lower_string()}")
    scale = Scale(name="Балл", type="integer", config={"min_value": 0, "max_value": 4})
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    question = Question(text="Можно переставить", scale_id=scale.id)
    db.add(version)
    db.add(question)
    db.commit()
    db.refresh(version)
    db.refresh(question)
    link = SurveyQuestion(
        survey_version_id=version.id,
        question_id=question.id,
        order_num=1,
        display_num=3,
        group="other",
    )
    db.add(link)
    db.commit()
    _login_admin(client, db)
    page = client.get(f"/surveys/{survey.id}")
    assert page.status_code == 200
    assert 'name="display_num"' in page.text
    assert 'name="group"' in page.text
    assert "Сохранить" in page.text
    saved = post(
        client,
        f"/surveys/{survey.id}",
        data={
            "question_id": str(question.id),
            "display_num": "1",
            "group": "Household",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    db.refresh(link)
    assert link.display_num == 1
    assert link.group == "Household"
    cleared = post(
        client,
        f"/surveys/{survey.id}",
        data={
            "question_id": str(question.id),
            "display_num": "",
            "group": "Household",
        },
        follow_redirects=False,
    )
    assert cleared.status_code == 400
    assert "обязателен" in cleared.text
    db.refresh(link)
    assert link.display_num == 1
    invalid = post(
        client,
        f"/surveys/{survey.id}",
        data={
            "question_id": str(question.id),
            "display_num": "нет",
            "group": "Household",
        },
    )
    assert invalid.status_code == 400
    assert "целым" in invalid.text
    db.refresh(link)
    assert link.display_num == 1


def test_expert_cannot_edit_survey_question_layout(
    client: TestClient, db: Session
) -> None:
    survey = Survey(name="Read only survey", slug=f"readonly-{random_lower_string()}")
    scale = Scale(name="Балл", type="integer", config={"min_value": 0, "max_value": 4})
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    question = Question(text="Только чтение", scale_id=scale.id)
    db.add(version)
    db.add(question)
    db.commit()
    db.refresh(version)
    db.refresh(question)
    link = SurveyQuestion(
        survey_version_id=version.id,
        question_id=question.id,
        order_num=1,
        display_num=1,
        group="other",
    )
    db.add(link)
    db.commit()
    _login_expert(client, db)
    page = client.get(f"/surveys/{survey.id}", follow_redirects=False)
    assert page.status_code == 403
    response = post(
        client,
        f"/surveys/{survey.id}",
        data={
            "question_id": str(question.id),
            "display_num": "2",
            "group": "Household",
        },
    )
    assert response.status_code == 403
    db.refresh(link)
    assert link.group == "other"
    assert link.display_num == 1


def test_survey_for_expert_flag_controls_markup_list(
    client: TestClient, db: Session
) -> None:
    owner = _create_owner(db, "Владелец разметки")
    markup_dog = Dog(name="Markup Dog")
    hidden_dog = Dog(name="Hidden Markup Dog")
    markup_survey = Survey(
        name="Анкета в разметке", slug=f"markup-{random_lower_string()}"
    )
    hidden_survey = Survey(
        name="Анкета вне разметки",
        slug=f"not-markup-{random_lower_string()}",
        for_expert=False,
    )
    db.add(markup_dog)
    db.add(hidden_dog)
    db.add(markup_survey)
    db.add(hidden_survey)
    db.commit()
    db.refresh(markup_dog)
    db.refresh(hidden_dog)
    db.refresh(markup_survey)
    db.refresh(hidden_survey)
    markup_version = SurveyVersion(survey_id=markup_survey.id, version_num=1)
    hidden_version = SurveyVersion(survey_id=hidden_survey.id, version_num=1)
    db.add(markup_version)
    db.add(hidden_version)
    db.commit()
    db.refresh(markup_version)
    db.refresh(hidden_version)
    markup_session = SurveySession(
        owner_id=owner.id,
        dog_id=markup_dog.id,
        survey_version_id=markup_version.id,
        status="finished",
    )
    hidden_session = SurveySession(
        owner_id=owner.id,
        dog_id=hidden_dog.id,
        survey_version_id=hidden_version.id,
        status="finished",
    )
    db.add(markup_session)
    db.add(hidden_session)
    db.commit()
    _login_superuser(client)

    listing = client.get("/surveys")
    assert listing.status_code == 200
    assert "В разметку" in listing.text
    assert "Анкета в разметке" in listing.text
    assert "Анкета вне разметки" in listing.text

    page = client.get(f"/surveys/{hidden_survey.id}")
    assert page.status_code == 200
    assert 'name="for_expert"' in page.text
    saved = post(
        client,
        f"/surveys/{hidden_survey.id}/for-expert",
        data={"for_expert": "false"},
        follow_redirects=False,
    )
    assert saved.status_code == 303
    db.refresh(hidden_survey)
    assert hidden_survey.for_expert is False

    sessions = client.get("/sessions", params={"filled": "0", "mine": ""})
    assert sessions.status_code == 200
    assert "Markup Dog" in sessions.text
    assert "Hidden Markup Dog" not in sessions.text

    enabled = post(
        client,
        f"/surveys/{hidden_survey.id}/for-expert",
        data={"for_expert": "true"},
        follow_redirects=False,
    )
    assert enabled.status_code == 303
    shown = client.get("/sessions", params={"filled": "0", "mine": ""})
    assert "Hidden Markup Dog" in shown.text


def test_session_for_expert_flag_hides_session_from_markup_list(
    client: TestClient, db: Session
) -> None:
    owner = _create_owner(db, "Владелец сессии разметки")
    visible_dog = Dog(name="Visible Session Dog")
    hidden_dog = Dog(name="Hidden Session Dog")
    survey = Survey(
        name="Session flag survey", slug=f"session-flag-{random_lower_string()}"
    )
    db.add(visible_dog)
    db.add(hidden_dog)
    db.add(survey)
    db.commit()
    db.refresh(visible_dog)
    db.refresh(hidden_dog)
    db.refresh(survey)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    db.add(
        SurveySession(
            owner_id=owner.id,
            dog_id=visible_dog.id,
            survey_version_id=version.id,
            status="finished",
            for_expert=True,
        )
    )
    db.add(
        SurveySession(
            owner_id=owner.id,
            dog_id=hidden_dog.id,
            survey_version_id=version.id,
            status="finished",
            for_expert=False,
        )
    )
    db.commit()
    _login_superuser(client)
    sessions = client.get("/sessions", params={"filled": "0", "mine": ""})
    assert sessions.status_code == 200
    assert "Visible Session Dog" in sessions.text
    assert "Hidden Session Dog" not in sessions.text


def test_json_api_is_gone(client: TestClient) -> None:
    response = client.get("/api/v1/surveys/")
    assert response.status_code == 404


def test_session_detail_groups_answers_by_cbarq_domains(
    client: TestClient, db: Session
) -> None:
    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    dog = Dog(name="Domain Dog")
    survey = Survey(name="Domain Survey", slug=f"domains-{random_lower_string()}")
    scale = Scale(
        name="Балл доменов",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(dog)
    db.add(survey)
    db.add(scale)
    group_labels = {
        "Excitability": {"name": "Возбудимость", "color": "var(--bs-orange)"},
        "Trainability": {
            "name": "Трудность дрессировки",
            "color": "var(--bs-green)",
        },
    }
    group_row = db.get(Dictionary, SURVEYS_QUESTIONS_GROUP_KEY)
    if group_row is None:
        db.add(
            Dictionary(
                key=SURVEYS_QUESTIONS_GROUP_KEY,
                value=group_labels,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    else:
        group_row.value = group_labels
        db.add(group_row)
    consts_value = {"c-barq-short-42": {"domain_threshold": 0.5, "reverse": [27, 28]}}
    consts_row = db.get(Dictionary, SURVEYS_QUESTIONS_CONSTS_KEY)
    if consts_row is None:
        db.add(
            Dictionary(
                key=SURVEYS_QUESTIONS_CONSTS_KEY,
                value=consts_value,
                created_by=user.id,
                updated_by=user.id,
            )
        )
    else:
        consts_row.value = consts_value
        db.add(consts_row)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    texts = {
        1: ("Возбуждается дома", "Excitability"),
        2: ("Возбуждается на улице", "Excitability"),
        11: ("Знакомая собака", "Dog_rivalry"),
        27: ("Сразу сидит", "Trainability"),
        28: ("Сразу жди", "Trainability"),
        29: ("Легко отвлекается", "Trainability"),
        32: ("Тянет поводок", "other"),
        99: ("Общий вопрос", "other"),
    }
    questions: dict[int, Question] = {}
    for order, (text, group) in texts.items():
        question = Question(text=text, scale_id=scale.id)
        db.add(question)
        db.commit()
        db.refresh(question)
        questions[order] = question
        db.add(
            SurveyQuestion(
                survey_version_id=version.id,
                question_id=question.id,
                order_num=order,
                display_num=order,
                group=group,
            )
        )
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    values = {1: 2, 2: 4, 27: 0, 32: 3, 99: 1}
    for order, value in values.items():
        db.add(
            AnswerEvent(
                surveys_session_id=session_row.id,
                survey_version_id=version.id,
                question_id=questions[order].id,
                value={"value": value},
            )
        )
    db.commit()
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert "По доменам" in page.text
    assert "Возбудимость" in page.text
    assert "7.50" in page.text
    assert "из 10" in page.text
    assert "2 из 2" in page.text
    assert "Трудность дрессировки" not in page.text
    assert "мало ответов" not in page.text
    assert "Dog_rivalry" not in page.text
    assert "Прочее" not in page.text
    assert "Вне скоринга" in page.text
    assert "Общий вопрос" in page.text
    assert 'id="category"' not in page.text
    flat = client.get(f"/sessions/{session_row.id}", params={"view": "flat"})
    assert flat.status_code == 200
    assert "Все категории" in flat.text
    assert "Возбуждается дома" in flat.text
    assert "Общий вопрос" in flat.text
    filtered = client.get(
        f"/sessions/{session_row.id}",
        params={"view": "flat", "answer": "10"},
    )
    assert "Возбуждается на улице" in filtered.text
    assert "Общий вопрос" not in filtered.text


def test_sessions_page_shows_answer_percent(client: TestClient, db: Session) -> None:
    owner = _create_owner(db, "Владелец процента списка")
    dog = Dog(name="Listed Percent Dog")
    empty_dog = Dog(name="Listed Empty Dog")
    survey = Survey(name="Listed Percent", slug=f"listed-{random_lower_string()}")
    scale = Scale(
        name="Балл списка", type="integer", config={"min_value": 0, "max_value": 4}
    )
    db.add(dog)
    db.add(empty_dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(empty_dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    empty_version = SurveyVersion(survey_id=survey.id, version_num=2)
    db.add(version)
    db.add(empty_version)
    db.commit()
    db.refresh(version)
    db.refresh(empty_version)
    first = Question(text="Список 1", scale_id=scale.id)
    second = Question(text="Список 2", scale_id=scale.id)
    db.add(first)
    db.add(second)
    db.commit()
    db.refresh(first)
    db.refresh(second)
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=first.id,
            order_num=1,
            display_num=1,
        )
    )
    db.add(
        SurveyQuestion(
            survey_version_id=version.id,
            question_id=second.id,
            order_num=2,
            display_num=2,
        )
    )
    answered = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    empty = SurveySession(
        owner_id=owner.id,
        dog_id=empty_dog.id,
        survey_version_id=empty_version.id,
        status="draft",
    )
    db.add(answered)
    db.add(empty)
    db.commit()
    db.refresh(answered)
    db.add(
        AnswerEvent(
            surveys_session_id=answered.id,
            survey_version_id=version.id,
            question_id=first.id,
            value={"value": -999},
            created_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
    )
    db.add(
        AnswerEvent(
            surveys_session_id=answered.id,
            survey_version_id=version.id,
            question_id=first.id,
            value={"value": 1},
            created_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
    )
    db.add(
        AnswerEvent(
            surveys_session_id=answered.id,
            survey_version_id=version.id,
            question_id=second.id,
            value={"value": -999},
            created_at=datetime(2026, 2, 1, tzinfo=UTC),
        )
    )
    db.commit()
    _login_superuser(client)
    page = client.get("/sessions", params={"filled": "0"})
    assert page.status_code == 200
    assert "Ответов, %" in page.text
    assert re.search(r"Listed Percent Dog</a>\s*</td>\s*<td>\s*50 %\s*</td>", page.text)
    assert re.search(r"Listed Empty Dog</a>\s*</td>\s*<td>\s*—\s*</td>", page.text)


def test_sessions_page_defaults_fill_threshold_to_90(
    client: TestClient, db: Session
) -> None:
    owner = _create_owner(db, "Владелец порога")
    survey = Survey(name="Fill Filter", slug=f"fill-{random_lower_string()}")
    scale = Scale(
        name="Балл порога", type="integer", config={"min_value": 0, "max_value": 4}
    )
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    questions = []
    for order, text in ((1, "Порог 1"), (2, "Порог 2")):
        question = Question(text=text, scale_id=scale.id)
        db.add(question)
        db.commit()
        db.refresh(question)
        questions.append(question)
        db.add(
            SurveyQuestion(
                survey_version_id=version.id,
                question_id=question.id,
                order_num=order,
                display_num=order,
            )
        )
    dogs = {
        "Fill Full Dog": (0, 1),
        "Fill Half Dog": (0,),
        "Fill Empty Dog": (),
    }
    for name, answered in dogs.items():
        dog = Dog(name=name)
        db.add(dog)
        db.commit()
        db.refresh(dog)
        row = SurveySession(
            owner_id=owner.id,
            dog_id=dog.id,
            survey_version_id=version.id,
            status="draft",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        for index in answered:
            db.add(
                AnswerEvent(
                    surveys_session_id=row.id,
                    survey_version_id=version.id,
                    question_id=questions[index].id,
                    value={"value": 1},
                    created_at=datetime(2026, 3, 1, tzinfo=UTC),
                )
            )
    db.commit()
    _login_superuser(client)

    default = client.get("/sessions")
    assert default.status_code == 200
    assert "Заполнение, %" in default.text
    assert 'id="filled"' in default.text
    assert 'value="90"' in default.text
    assert "users_sort" not in default.text
    assert "Fill Full Dog" in default.text
    assert "Fill Half Dog" not in default.text
    assert "Fill Empty Dog" not in default.text

    half = client.get("/sessions", params={"filled": "50"})
    assert "Fill Full Dog" in half.text
    assert "Fill Half Dog" in half.text
    assert "Fill Empty Dog" not in half.text

    everything = client.get("/sessions", params={"filled": "0"})
    assert "Fill Empty Dog" in everything.text
    cleared = client.get("/sessions", params={"filled": ""})
    assert "Fill Empty Dog" in cleared.text
    invalid = client.get("/sessions", params={"filled": "nope"})
    assert "Fill Full Dog" in invalid.text
    assert "Fill Half Dog" not in invalid.text

    user = db.exec(select(User).where(User.email == settings.FIRST_SUPERUSER)).first()
    assert user
    db.add(
        Dictionary(
            key="sessions::list",
            value={"filled_default": 50},
            created_by=user.id,
            updated_by=user.id,
        )
    )
    db.commit()
    from_dictionary = client.get("/sessions")
    assert 'value="50"' in from_dictionary.text
    assert "Fill Full Dog" in from_dictionary.text
    assert "Fill Half Dog" in from_dictionary.text
    assert "Fill Empty Dog" not in from_dictionary.text
    row = db.get(Dictionary, "sessions::list")
    assert row is not None
    db.delete(row)
    db.commit()


def _queue_session(
    db: Session,
    *,
    owner: Owner,
    version: SurveyVersion,
    recommendation: Recommendation,
    raters: list[User],
    name: str,
    cluster: str | None,
    created_at: datetime,
    evaluations: int,
) -> None:
    dog = Dog(name=name)
    db.add(dog)
    db.commit()
    db.refresh(dog)
    row = SurveySession(
        owner_id=owner.id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
        cluster=cluster,
        created_at=created_at,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    for rater in raters[:evaluations]:
        db.add(
            SessionRecommendation(
                user_id=rater.id,
                session_id=row.id,
                recommendation_id=recommendation.id,
                chart_number=0,
                weight=1.0,
            )
        )
    db.commit()


def test_expert_session_list_caps_evaluations_and_sorts_by_cluster(
    client: TestClient, db: Session
) -> None:
    owner = _create_owner(db, "Владелец очереди")
    survey = Survey(name="Queue Survey", slug=f"queue-{random_lower_string()}")
    recommendation = Recommendation(
        name="Оценка очереди",
        slug=f"queue-rec-{random_lower_string()}",
        text="Текст.",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(survey)
    db.add(recommendation)
    db.commit()
    db.refresh(survey)
    db.refresh(recommendation)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    rater_password = f"Pass1-{random_lower_string()[:8]}"
    raters = [
        crud.create_user(
            session=db,
            user_create=UserCreate(
                email=f"rater-{index}-{random_lower_string()}@example.com",
                password=rater_password
                if index == 0
                else f"Pass1-{random_lower_string()[:8]}",
                group=UserGroup.EXPERT,
            ),
        )
        for index in range(6)
    ]
    specs = (
        ("Queue A Many", "a", datetime(2026, 1, 1, tzinfo=UTC), 3),
        ("Queue A None", "a", datetime(2026, 1, 4, tzinfo=UTC), 0),
        ("Queue B One", "b", datetime(2026, 1, 2, tzinfo=UTC), 1),
        ("Queue Cap Five", None, datetime(2026, 1, 3, tzinfo=UTC), 5),
        ("Queue Too Many", "a", datetime(2026, 1, 6, tzinfo=UTC), 6),
    )
    for name, cluster, created_at, evaluations in specs:
        _queue_session(
            db,
            owner=owner,
            version=version,
            recommendation=recommendation,
            raters=raters,
            name=name,
            cluster=cluster,
            created_at=created_at,
            evaluations=evaluations,
        )

    _login_expert(client, db)
    expert_page = client.get("/sessions", params={"filled": "0"})
    assert expert_page.status_code == 200
    assert "Оценили" not in expert_page.text
    assert "<th>Кластер</th>" not in expert_page.text
    assert "Queue Too Many" not in expert_page.text
    assert "Queue A Many" not in expert_page.text
    assert "Queue Cap Five" not in expert_page.text
    expert_order = (
        "Queue A None",
        "Queue B One",
    )
    positions = [expert_page.text.index(name) for name in expert_order]
    assert positions == sorted(positions)
    assert "mine=no" in str(expert_page.url)
    assert 'value="no" selected' in expert_page.text

    post(
        client,
        "/login",
        data={"email": raters[0].email, "password": rater_password},
    )
    own = client.get("/sessions", params={"mine": "yes", "filled": "0"})
    assert own.status_code == 200
    assert 'value="yes" selected' in own.text
    assert "Queue A Many" in own.text
    assert "Queue Too Many" in own.text
    assert "Queue Cap Five" in own.text
    assert "Queue A None" not in own.text
    hidden = client.get("/sessions", params={"mine": "no", "filled": "0"})
    assert "Queue A Many" not in hidden.text
    assert "Queue Too Many" not in hidden.text
    assert "Queue A None" in hidden.text

    shared_order = (
        "Queue Too Many",
        "Queue B One",
        "Queue Cap Five",
        "Queue A Many",
        "Queue A None",
    )
    _login_moderator(client, db)
    moderator_page = client.get("/sessions", params={"filled": "0"})
    assert "Оценили" not in moderator_page.text
    assert "<th>Кластер</th>" not in moderator_page.text
    moderator_positions = [moderator_page.text.index(name) for name in shared_order]
    assert moderator_positions == sorted(moderator_positions)

    _login_admin(client, db)
    admin_page = client.get("/sessions", params={"filled": "0", "users_sort": "desc"})
    assert ">Оценили<" in admin_page.text
    assert "<th>Кластер</th>" in admin_page.text
    assert re.search(
        r"Queue A Many</a>\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*a\s*</td>",
        admin_page.text,
    )
    assert re.search(
        r"Queue Cap Five</a>\s*</td>\s*<td>\s*—\s*</td>\s*<td>\s*—\s*</td>",
        admin_page.text,
    )
    assert ">Оценили</a>" not in admin_page.text
    assert "users_sort" not in admin_page.text
    admin_positions = [admin_page.text.index(name) for name in shared_order]
    assert admin_positions == sorted(admin_positions)


def test_recommendation_submit_keeps_the_open_view(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, _user = _session_with_recommendation_catalog(db)
    _login_superuser(client)
    summary = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert summary.status_code == 200
    assert 'name="view" value="summary"' in summary.text
    assert 'class="view-tab view-tab-active">Сводка' in summary.text

    added = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id), "view": "summary"},
        follow_redirects=False,
    )
    assert added.status_code == 303
    assert added.headers["location"] == f"/sessions/{session_row.id}?view=summary"

    duplicate = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id), "view": "summary"},
    )
    assert duplicate.status_code == 400
    assert "уже добавлена" in duplicate.text
    assert 'name="view" value="summary"' in duplicate.text
    assert 'class="view-tab view-tab-active">Сводка' in duplicate.text

    saved_row = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.session_id == session_row.id
        )
    ).first()
    assert saved_row is not None
    saved = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": str(saved_row.id),
            "chart_number": "2",
            "weight": "0.4",
            "comment": "уточнение",
            "view": "flat",
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert saved.headers["location"] == f"/sessions/{session_row.id}?view=flat"

    deleted = post(
        client,
        f"/sessions/{session_row.id}/recommendations/{saved_row.id}/delete",
        data={"view": "summary"},
        follow_redirects=False,
    )
    assert deleted.status_code == 303
    assert deleted.headers["location"] == f"/sessions/{session_row.id}?view=summary"

    unknown = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id), "view": "sideways"},
        follow_redirects=False,
    )
    assert unknown.status_code == 303
    assert unknown.headers["location"] == f"/sessions/{session_row.id}"


def test_health_check(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_post_without_csrf_token_is_rejected(client: TestClient) -> None:
    client.get("/login")
    response = client.post(
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "CSRF check failed"


def test_post_with_foreign_csrf_token_is_rejected(client: TestClient) -> None:
    client.get("/login")
    response = client.post(
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
            "csrf_token": "not-the-cookie",
        },
        follow_redirects=False,
    )
    assert response.status_code == 403


def test_logout_is_post_only(client: TestClient) -> None:
    missing = client.get("/logout", follow_redirects=False)
    assert missing.status_code == 405
    response = post(client, "/logout", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"
    post(
        client,
        "/login",
        data={
            "email": settings.FIRST_SUPERUSER,
            "password": settings.FIRST_SUPERUSER_PASSWORD,
        },
        follow_redirects=False,
    )


def _session_for_summary(db: Session) -> SurveySession:
    dog = Dog(name="Summary Dog", history="Живёт с семьёй 2 месяца")
    survey = Survey(name="Summary Survey", slug=f"summary-{random_lower_string()}")
    scale = Scale(
        name="Балл",
        type="integer",
        config={"min_value": 0, "max_value": 4},
    )
    db.add(dog)
    db.add(survey)
    db.add(scale)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    db.refresh(scale)
    version = SurveyVersion(survey_id=survey.id, version_num=1)
    db.add(version)
    db.commit()
    db.refresh(version)
    questions: dict[int, Question] = {}
    for order, group, text in (
        (1, "Excitability", "Возбуждается"),
        (2, "Excitability", "Лает"),
        (10, "Aggression", "Кусается"),
        (11, "Aggression", "Рычит"),
    ):
        question = Question(text=text, scale_id=scale.id)
        db.add(question)
        db.commit()
        db.refresh(question)
        questions[order] = question
        db.add(
            SurveyQuestion(
                survey_version_id=version.id,
                question_id=question.id,
                order_num=order,
                display_num=order,
                group=group,
            )
        )
    session_row = SurveySession(
        owner_id=_create_owner(db).id,
        dog_id=dog.id,
        survey_version_id=version.id,
        status="draft",
    )
    db.add(session_row)
    db.commit()
    db.refresh(session_row)
    for order, value in ((1, 0), (2, 0), (10, 4), (11, 2)):
        db.add(
            AnswerEvent(
                surveys_session_id=session_row.id,
                survey_version_id=version.id,
                question_id=questions[order].id,
                value={"value": value},
            )
        )
    db.commit()
    return session_row


def test_session_summary_tab_empty_without_gigachat(
    client: TestClient, db: Session, monkeypatch: Any
) -> None:
    monkeypatch.setattr(settings, "GIGACHAT_AUTH_KEY", None)
    session_row = _session_for_summary(db)
    _login_superuser(client)
    page = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert page.status_code == 200
    assert "Сводка" in page.text
    assert "Рассказ для эксперта" not in page.text
    assert "Сводка по правилам" not in page.text
    assert "Тревожные сигналы" not in page.text
    assert "Сформировать текст GigaChat" not in page.text
    assert ">Сводка</span>" in page.text
    assert "?view=flat" in page.text


def test_session_summary_generate_button_admin_only(
    client: TestClient, db: Session, monkeypatch: Any
) -> None:
    monkeypatch.setattr(settings, "GIGACHAT_AUTH_KEY", "test-key")
    session_row = _session_for_summary(db)

    _login_expert(client, db)
    expert_page = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert expert_page.status_code == 200
    assert "Сформировать текст GigaChat" not in expert_page.text
    expert_post = post(
        client,
        f"/sessions/{session_row.id}/summary",
        follow_redirects=False,
    )
    assert expert_post.status_code == 403

    _login_admin(client, db)
    admin_page = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert admin_page.status_code == 200
    assert "Сформировать текст GigaChat" in admin_page.text


def test_session_summary_post_without_key_returns_400(
    client: TestClient, db: Session, monkeypatch: Any
) -> None:
    monkeypatch.setattr(settings, "GIGACHAT_AUTH_KEY", None)
    session_row = _session_for_summary(db)
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/summary",
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "GigaChat не настроен" in response.text


def test_session_summary_post_saves_gigachat_text(
    client: TestClient, db: Session, monkeypatch: Any
) -> None:
    import json

    from app.services import gigachat as gigachat_service

    monkeypatch.setattr(settings, "GIGACHAT_AUTH_KEY", "test-key")
    session_row = _session_for_summary(db)

    class _FakeClient:
        model = "GigaChat-2-Max"
        enabled = True

        def rewrite_summary(
            self,
            *,
            facts_payload: dict[str, Any],
            anonymized_history: str,
            model: str | None = None,
        ) -> str:
            assert facts_payload["overview"]
            assert "семья" in anonymized_history or anonymized_history
            _ = model
            return json.dumps(
                {
                    "narrative": (
                        "У нас собака живёт с семьёй 2 месяца. "
                        "Замечаем рычание и укусы чаще, чем возбуждение."
                    ),
                },
                ensure_ascii=False,
            )

    monkeypatch.setattr(gigachat_service, "get_client", lambda: _FakeClient())
    _login_superuser(client)
    response = post(
        client,
        f"/sessions/{session_row.id}/summary",
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/sessions/{session_row.id}?view=summary"
    db.refresh(session_row)
    assert session_row.summary is not None
    assert "живёт с семьёй 2 месяца" in session_row.summary["narrative"]
    page = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert page.status_code == 200
    assert "Рассказ для эксперта" in page.text
    assert "Черновик, сгенерирован GigaChat-2-Max" in page.text
    assert "живёт с семьёй 2 месяца" in page.text
    assert "Сильные стороны" not in page.text
    assert "Ответы изменились после генерации" not in page.text
    assert "Обновить" in page.text

    link = db.exec(
        select(SurveyQuestion).where(
            SurveyQuestion.survey_version_id == session_row.survey_version_id,
            SurveyQuestion.order_num == 1,
        )
    ).first()
    assert link is not None
    db.add(
        AnswerEvent(
            surveys_session_id=session_row.id,
            survey_version_id=session_row.survey_version_id,
            question_id=link.question_id,
            value={"value": 4},
        )
    )
    db.commit()
    after_change = client.get(f"/sessions/{session_row.id}", params={"view": "summary"})
    assert "Ответы изменились после генерации" not in after_change.text
    assert "Рассказ для эксперта" in after_change.text
    assert "живёт с семьёй 2 месяца" in after_change.text
    assert "Обновить" in after_change.text


def _stats_user(
    db: Session,
    group: UserGroup,
    *,
    full_name: str | None = None,
) -> User:
    return crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"stats-{random_lower_string()}@example.com",
            password=f"Stat1-{random_lower_string()[:8]}",
            group=group,
            full_name=full_name,
        ),
    )


def _stats_session(db: Session, owner: Owner, name: str) -> SurveySession:
    dog = Dog(name=name)
    survey = Survey(name=name, slug=f"stats-{random_lower_string()}")
    db.add(dog)
    db.add(survey)
    db.commit()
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


def _stats_assign(
    db: Session,
    user: User,
    session_row: SurveySession,
    count: int,
    *,
    when: datetime | None = None,
) -> None:
    for _ in range(count):
        recommendation = Recommendation(
            name=f"Стат {random_lower_string()}",
            slug=f"stats-rec-{random_lower_string()}",
            text="Текст рекомендации",
        )
        db.add(recommendation)
        db.commit()
        db.refresh(recommendation)
        payload: dict[str, Any] = {
            "user_id": user.id,
            "session_id": session_row.id,
            "recommendation_id": recommendation.id,
            "chart_number": 0,
            "weight": 1.0,
        }
        if when is not None:
            payload["created_at"] = when
        db.add(SessionRecommendation(**payload))
    db.commit()


def _stats_today() -> str:
    return datetime.now(ZoneInfo(settings.DAILY_STATS_TZ)).strftime("%d.%m.%Y")


def _compact_html(html: str) -> str:
    return re.sub(r"\s+", " ", html)


def _stats_card(html: str, element_id: str) -> int:
    match = re.search(rf'id="{element_id}">(\d+)<', html)
    assert match is not None
    return int(match.group(1))


def test_stats_counts_include_every_author(client: TestClient, db: Session) -> None:
    _login_moderator(client, db)
    before = client.get("/stats")
    assert before.status_code == 200
    surveys = _stats_card(before.text, "stats-surveys")
    evaluations = _stats_card(before.text, "stats-evaluations")
    recommendations = _stats_card(before.text, "stats-recommendations")

    owner = _create_owner(db, "Владелец статистики")
    first = _stats_session(db, owner, "Анкета 1")
    second = _stats_session(db, owner, "Анкета 2")
    admin_only = _stats_session(db, owner, "Анкета только админа")
    alpha = _stats_user(db, UserGroup.EXPERT, full_name="Эксперт Альфа")
    beta = _stats_user(db, UserGroup.EXPERT)
    idle = _stats_user(db, UserGroup.EXPERT, full_name="Эксперт Пустой")
    admin = _stats_user(db, UserGroup.ADMIN, full_name="Админ Статистики")
    _stats_assign(db, alpha, first, 1)
    _stats_assign(db, alpha, second, 1)
    _stats_assign(db, beta, second, 1)
    _stats_assign(db, admin, first, 1)
    _stats_assign(db, admin, admin_only, 1)

    page = client.get("/stats")
    assert page.status_code == 200
    assert "Обработок анкет экспертами" not in page.text
    assert "<th>Пользователь</th>" in page.text
    assert _stats_card(page.text, "stats-surveys") == surveys + 3
    assert _stats_card(page.text, "stats-evaluations") == evaluations + 5
    assert _stats_card(page.text, "stats-recommendations") == recommendations + 5
    checkbox = re.search(r'id="active"[^>]*>', page.text)
    assert checkbox is not None
    assert "checked" in checkbox.group(0)
    compact = _compact_html(page.text)
    today = _stats_today()
    assert "<th>Первая разметка</th>" in page.text
    assert "<th>Последняя разметка</th>" in page.text
    assert (
        f"<td>Эксперт Альфа</td> <td>2</td> <td>{today}</td> <td>{today}</td> "
        "<td>1,0</td> <td>1,0</td>"
    ) in compact
    assert (
        f"<td>{beta.email}</td> <td>1</td> <td>{today}</td> <td>{today}</td> "
        "<td>1,0</td> <td>1,0</td>"
    ) in compact
    assert (
        f"<td>Админ Статистики</td> <td>2</td> <td>{today}</td> <td>{today}</td> "
        "<td>1,0</td> <td>1,0</td>"
    ) in compact
    assert "Эксперт Пустой" not in page.text

    same = client.get("/stats", params={"active": "1"})
    assert "Эксперт Пустой" not in same.text
    assert _stats_card(same.text, "stats-evaluations") == evaluations + 5

    everyone = client.get("/stats", params={"active": "0"})
    assert everyone.status_code == 200
    assert _stats_card(everyone.text, "stats-surveys") == surveys + 3
    checkbox = re.search(r'id="active"[^>]*>', everyone.text)
    assert checkbox is not None
    assert "checked" not in checkbox.group(0)
    assert (
        "<td>Эксперт Пустой</td> <td>0</td> <td>—</td> <td>—</td> <td>—</td> <td>—</td>"
    ) in _compact_html(everyone.text)
    assert idle.email not in everyone.text
    assert (
        f"<td>Админ Статистики</td> <td>2</td> <td>{today}</td> <td>{today}</td> "
        "<td>1,0</td> <td>1,0</td>"
    ) in _compact_html(everyone.text)

    _login_admin(client, db)
    assert client.get("/stats").status_code == 200
    _login_superuser(client)
    assert client.get("/stats").status_code == 200
    _login_expert(client, db)
    assert client.get("/stats", follow_redirects=False).status_code == 403


def test_stats_average_and_median(client: TestClient, db: Session) -> None:
    _login_moderator(client, db)
    before = client.get("/stats")
    surveys = _stats_card(before.text, "stats-surveys")
    evaluations = _stats_card(before.text, "stats-evaluations")
    recommendations = _stats_card(before.text, "stats-recommendations")

    owner = _create_owner(db, "Владелец медианы")
    expert = _stats_user(db, UserGroup.EXPERT, full_name="Эксперт Медиана")
    for count in (1, 2, 6):
        _stats_assign(db, expert, _stats_session(db, owner, f"Медиана {count}"), count)

    page = client.get("/stats")
    assert page.status_code == 200
    assert _stats_card(page.text, "stats-surveys") == surveys + 3
    assert _stats_card(page.text, "stats-evaluations") == evaluations + 3
    assert _stats_card(page.text, "stats-recommendations") == recommendations + 9
    today = _stats_today()
    assert (
        f"<td>Эксперт Медиана</td> <td>3</td> <td>{today}</td> <td>{today}</td> "
        "<td>3,0</td> <td>2,0</td>"
    ) in _compact_html(page.text)


def test_stats_first_and_last_markup_dates(client: TestClient, db: Session) -> None:
    _login_moderator(client, db)
    owner = _create_owner(db, "Владелец дат разметки")
    expert = _stats_user(db, UserGroup.EXPERT, full_name="Эксперт Даты")
    first = _stats_session(db, owner, "Первая анкета дат")
    last = _stats_session(db, owner, "Последняя анкета дат")
    _stats_assign(
        db,
        expert,
        first,
        1,
        when=datetime(2026, 3, 1, 12, 0, tzinfo=UTC),
    )
    _stats_assign(
        db,
        expert,
        last,
        1,
        when=datetime(2026, 3, 10, 21, 30, tzinfo=UTC),
    )

    page = client.get("/stats")
    assert page.status_code == 200
    assert (
        "<td>Эксперт Даты</td> <td>2</td> <td>01.03.2026</td> <td>11.03.2026</td> "
        "<td>1,0</td> <td>1,0</td>"
    ) in _compact_html(page.text)


def test_stats_send_to_telegram_now(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _login_moderator(client, db)
    page = client.get("/stats")
    assert page.status_code == 200
    assert "Опубликовать" in page.text
    assert 'action="/stats/telegram"' in page.text

    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", None)
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_IDS", None)
    missing = post(client, "/stats/telegram", follow_redirects=False)
    assert missing.status_code == 303
    assert missing.headers["location"] == "/stats?telegram=missing"
    shown = client.get(missing.headers["location"])
    assert "Telegram не настроен" in shown.text

    sent: list[str] = []
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "secret-token")
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_IDS", "@chan")

    def _send(text: str) -> list[str]:
        sent.append(text)
        return []

    monkeypatch.setattr("app.admin.routes.stats.send_message", _send)
    delivered = post(client, "/stats/telegram", follow_redirects=False)
    assert delivered.status_code == 303
    assert delivered.headers["location"] == "/stats?telegram=sent"
    shown = client.get(delivered.headers["location"])
    assert "Статистика отправлена в канал" in shown.text
    assert sent and sent[0].startswith("Статистика разметки за ")

    _login_expert(client, db)
    forbidden = post(client, "/stats/telegram", follow_redirects=False)
    assert forbidden.status_code == 403


def _permission_form(
    *,
    grant: dict[UserGroup, set[Permission]] | None = None,
    revoke: dict[UserGroup, set[Permission]] | None = None,
) -> dict[str, list[str]]:
    values: list[str] = []
    for role in CONFIGURABLE_ROLES:
        perms = set(DEFAULT_ROLE_PERMISSIONS[role])
        if grant and role in grant:
            perms.update(grant[role])
        if revoke and role in revoke:
            perms.difference_update(revoke[role])
        values.extend(f"{role.value}:{perm.value}" for perm in perms)
    return {"perm": values}


def test_moderator_can_view_dogs_but_not_edit(client: TestClient, db: Session) -> None:
    dog = Dog(name="Собака модератора", status="unknown")
    db.add(dog)
    db.commit()
    db.refresh(dog)
    _login_moderator(client, db)
    assert client.get("/dogs").status_code == 200
    page = client.get(f"/dogs/{dog.id}")
    assert page.status_code == 200
    assert 'href="/dogs"' in page.text
    blocked = post(
        client,
        f"/dogs/{dog.id}",
        data={"name": "Нельзя", "status": "shelter"},
        follow_redirects=False,
    )
    assert blocked.status_code == 403
    db.refresh(dog)
    assert dog.name == "Собака модератора"


def test_admin_reads_foreign_recommendations_and_superuser_edits_them(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, author = _session_with_recommendation_catalog(db)
    foreign = SessionRecommendation(
        user_id=author.id,
        session_id=session_row.id,
        recommendation_id=recommendation.id,
        chart_number=0,
        weight=1.0,
        comment="чужой комментарий",
    )
    db.add(foreign)
    db.commit()
    db.refresh(foreign)
    foreign_id = foreign.id
    own_catalog = _active_recommendation(db, "Своя для админа")
    admin = _login_admin(client, db)
    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert "чужой комментарий" in page.text
    assert "disabled" in page.text
    delete_path = f"/sessions/{session_row.id}/recommendations/{foreign_id}/delete"
    assert delete_path not in page.text

    added = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(own_catalog.id)},
        follow_redirects=False,
    )
    assert added.status_code == 303
    db.expire_all()
    own = db.exec(
        select(SessionRecommendation).where(SessionRecommendation.user_id == admin.id)
    ).one()
    saved = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(own.id)],
            "chart_number": ["1"],
            "weight": ["1"],
            "comment": ["свой комментарий"],
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    db.expire_all()
    own = db.get(SessionRecommendation, own.id)
    assert own is not None
    assert own.comment == "свой комментарий"
    forged = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(foreign_id)],
            "chart_number": ["2"],
            "weight": ["0.2"],
            "comment": ["подмена"],
        },
        follow_redirects=False,
    )
    assert forged.status_code == 403
    db.expire_all()
    foreign = db.get(SessionRecommendation, foreign_id)
    assert foreign is not None
    assert foreign.comment == "чужой комментарий"
    forged_delete = post(client, delete_path, follow_redirects=False)
    assert forged_delete.status_code == 403

    _login_superuser(client)
    edited = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(foreign_id)],
            "chart_number": ["2"],
            "weight": ["0.2"],
            "comment": ["правка суперпользователя"],
        },
        follow_redirects=False,
    )
    assert edited.status_code == 303
    db.expire_all()
    foreign = db.get(SessionRecommendation, foreign_id)
    assert foreign is not None
    assert foreign.comment == "правка суперпользователя"
    removed = post(client, delete_path, follow_redirects=False)
    assert removed.status_code == 303
    db.expire_all()
    assert db.get(SessionRecommendation, foreign_id) is None


def test_permissions_page_is_superuser_only(client: TestClient, db: Session) -> None:
    _login_admin(client, db)
    for path in ("/permissions",):
        assert client.get(path, follow_redirects=False).status_code == 403
    for role_login in (_login_expert, _login_moderator, _login_auditor):
        role_login(client, db)
        assert client.get("/permissions", follow_redirects=False).status_code == 403
        assert (
            post(
                client, "/permissions", data={"perm": []}, follow_redirects=False
            ).status_code
            == 403
        )
        assert (
            post(client, "/permissions/reset", follow_redirects=False).status_code
            == 403
        )
    _login_superuser(client)
    page = client.get("/permissions")
    assert page.status_code == 200
    assert "Права ролей" in page.text
    assert "dogs.view" in page.text
    assert 'href="/permissions"' in page.text


def test_superuser_can_grant_and_revoke_role_permissions(
    client: TestClient, db: Session
) -> None:
    dog = Dog(name="Гибкие права", status="unknown")
    survey = Survey(name="Гибкая анкета", slug=f"flex-{random_lower_string()}")
    db.add(dog)
    db.add(survey)
    db.commit()
    db.refresh(dog)
    db.refresh(survey)
    try:
        _login_superuser(client)
        granted = post(
            client,
            "/permissions",
            data=_permission_form(grant={UserGroup.EXPERT: {Permission.SURVEYS_VIEW}}),
            follow_redirects=False,
        )
        assert granted.status_code == 303
        assert granted.headers["location"] == "/permissions?saved=1"
        saved = client.get("/permissions?saved=1")
        assert "Права сохранены" in saved.text

        _login_expert(client, db)
        home = client.get("/")
        assert 'href="/surveys"' in home.text
        assert client.get("/surveys").status_code == 200

        _login_superuser(client)
        revoked = post(
            client,
            "/permissions",
            data=_permission_form(revoke={UserGroup.EXPERT: {Permission.DOGS_VIEW}}),
            follow_redirects=False,
        )
        assert revoked.status_code == 303
        _login_expert(client, db)
        home = client.get("/")
        assert 'href="/dogs"' not in home.text
        assert client.get("/dogs", follow_redirects=False).status_code == 403

        _login_superuser(client)
        auditor_edit = post(
            client,
            "/permissions",
            data=_permission_form(grant={UserGroup.AUDITOR: {Permission.DOGS_EDIT}}),
            follow_redirects=False,
        )
        assert auditor_edit.status_code == 303
        _login_auditor(client, db)
        dog_page = client.get(f"/dogs/{dog.id}")
        assert "Сохранить" in dog_page.text
        updated = post(
            client,
            f"/dogs/{dog.id}",
            data={"name": "Переименована аудитором", "status": dog.status},
            follow_redirects=False,
        )
        assert updated.status_code == 303
        db.expire_all()
        renamed = db.get(Dog, dog.id)
        assert renamed is not None
        assert renamed.name == "Переименована аудитором"

        _login_superuser(client)
        reset = post(client, "/permissions/reset", follow_redirects=False)
        assert reset.status_code == 303
        assert reset.headers["location"] == "/permissions?reset=1"
        notice = client.get("/permissions?reset=1")
        assert "Права сброшены к значениям по умолчанию" in notice.text
        _login_expert(client, db)
        assert client.get("/dogs").status_code == 200
        assert client.get("/surveys", follow_redirects=False).status_code == 403
        _login_auditor(client, db)
        assert "Сохранить" not in client.get(f"/dogs/{dog.id}").text
    finally:
        reset_permission_matrix(db)


def _row_html(html: str, name: str) -> str:
    for chunk in html.split("<tr"):
        row = chunk.split("</tr>", 1)[0]
        if name in row:
            return row
    raise AssertionError(name)


def test_save_shows_recommendation_limits_without_blocking(
    client: TestClient, db: Session
) -> None:
    session_row, recommendation, _user = _session_with_recommendation_catalog(db)
    _login_superuser(client)
    added = post(
        client,
        f"/sessions/{session_row.id}/recommendations",
        data={"catalog_id": str(recommendation.id)},
        follow_redirects=False,
    )
    assert added.status_code == 303
    saved_row = db.exec(
        select(SessionRecommendation).where(
            SessionRecommendation.session_id == session_row.id
        )
    ).one()
    saved = post(
        client,
        f"/sessions/{session_row.id}/recommendations/save",
        data={
            "recommendation_id": [str(saved_row.id)],
            "chart_number": ["0"],
            "weight": ["1"],
            "comment": ["оставляем"],
        },
        follow_redirects=False,
    )
    assert saved.status_code == 303
    assert saved.headers["location"] == f"/sessions/{session_row.id}"
    db.refresh(saved_row)
    assert saved_row.comment == "оставляем"
    assert saved_row.chart_number == 0

    page = client.get(f"/sessions/{session_row.id}")
    assert page.status_code == 200
    assert "alert-danger" in page.text
    assert "Высокая важность у 1 рекомендации, нужно ровно 2" in page.text
    assert "is-invalid" in page.text


def test_sessions_list_warns_about_own_recommendation_limits(
    client: TestClient, db: Session
) -> None:
    expert = _login_expert(client, db)
    other = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"limits-other-{random_lower_string()}@example.com",
            password=f"Lim1-{random_lower_string()[:8]}",
        ),
    )
    broken = _survey_session_for_limits(db, "Плохая разметка")
    valid = _survey_session_for_limits(db, "Ровная разметка")
    _assign_limit(db, user_id=expert.id, session_id=broken.id, chart_number=0)
    _assign_limit(db, user_id=expert.id, session_id=valid.id, chart_number=0)
    _assign_limit(db, user_id=expert.id, session_id=valid.id, chart_number=0)
    for _ in range(3):
        _assign_limit(db, user_id=other.id, session_id=valid.id, chart_number=0)

    queue = client.get("/sessions", params={"mine": "no", "filled": "0"})
    assert queue.status_code == 200
    assert "1 анкета с нарушением правил разметки" in queue.text
    assert 'href="/sessions?mine=yes"' in queue.text
    assert "Плохая разметка" not in queue.text

    mine = client.get("/sessions", params={"mine": "yes", "filled": "0"})
    assert "table-danger" in _row_html(mine.text, "Плохая разметка")
    assert "table-danger" not in _row_html(mine.text, "Ровная разметка")


def test_sessions_list_has_no_limit_notice_without_violations(
    client: TestClient, db: Session
) -> None:
    _login_expert(client, db)
    page = client.get("/sessions", params={"mine": "no"})
    assert page.status_code == 200
    assert "с нарушением правил разметки" not in page.text
    assert 'href="/sessions?mine=yes"' not in page.text


def _survey_session_for_limits(db: Session, dog_name: str) -> SurveySession:
    owner = Owner(name=f"Владелец {dog_name}")
    dog = Dog(name=dog_name)
    survey = Survey(name=dog_name, slug=f"limit-page-{random_lower_string()}")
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


def _assign_limit(
    db: Session, *, user_id: uuid.UUID, session_id: uuid.UUID, chart_number: int
) -> None:
    recommendation = Recommendation(
        name="Пункт",
        slug=f"limit-page-rec-{random_lower_string()}",
        text="Текст.",
        status=RecommendationStatus.ACTIVE,
    )
    db.add(recommendation)
    db.commit()
    db.refresh(recommendation)
    db.add(
        SessionRecommendation(
            user_id=user_id,
            session_id=session_id,
            recommendation_id=recommendation.id,
            chart_number=chart_number,
            weight=1.0,
        )
    )
    db.commit()


def test_permissions_save_rejects_garbage(client: TestClient) -> None:
    _login_superuser(client)
    response = post(
        client,
        "/permissions",
        data={"perm": ["not-a-permission"]},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "Некорректные данные прав" in response.text


def test_mobile_navbar_assets_allowed_by_stand_csp(client: TestClient) -> None:
    """Мобильное меню открывается при CSP стенда: скрипты только с 'self'.

    На ширине < lg Bootstrap прячет #admin-nav, пока свой JS не добавит .show.
    Иконка — inline SVG: data: SVG из CSS Bootstrap стенд не рисует.
    """
    _login_superuser(client)
    home = client.get("/")
    assert home.status_code == 200
    nav_match = re.search(r"<nav\b[\s\S]*?</nav>", home.text)
    assert nav_match is not None
    nav = nav_match.group(0)
    assert 'aria-controls="admin-nav"' in nav
    assert 'id="admin-nav"' in nav
    assert "navbar-toggler" in nav

    script_srcs = re.findall(r'<script[^>]+src="([^"]+)"', home.text)
    assert script_srcs
    for src in script_srcs:
        assert src.startswith("/"), (
            "stand CSP default-src 'self' blocks script from "
            f"{src}; mobile menu cannot expand"
        )
    assert "/static/admin.js" in script_srcs
    admin_js = client.get("/static/admin.js")
    assert admin_js.status_code == 200
    assert "navbar-toggler" in admin_js.text
    assert 'classList.toggle("show")' in admin_js.text

    toggler_html = re.search(r"<button\b[^>]*navbar-toggler[\s\S]*?</button>", nav)
    assert toggler_html is not None
    assert "<svg" in toggler_html.group(0)
    theme = client.get("/static/theme.css")
    assert theme.status_code == 200
    assert "background-image: none" in theme.text
