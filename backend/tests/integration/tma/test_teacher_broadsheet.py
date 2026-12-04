"""HTTP-level class scope, locked-only marks and fixed-query broadsheet checks."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, call

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import event

from app.core.dependencies.db import get_db
from app.core.dependencies.route_guards import get_current_teacher
from app.core.exception_handlers import register_exception_handlers
from app.modules.media.models import (
    MediaAsset,
    MediaOwnerType,
    MediaPurpose,
    MediaStatus,
    MediaVisibility,
)
from app.modules.report_cards import broadsheet_service
from app.modules.report_cards.comment_router import teacher_comment_router
from app.modules.student_academics.models import (
    AcademicResultStatus,
    GradingScale,
    StudentAssessmentScore,
    StudentSubjectResult,
)


@pytest.mark.asyncio
async def test_broadsheet_scope_locked_marks_and_query_bounds(tma_world, test_engine, monkeypatch):
    w = tma_world
    w.rooms[0].teacher_membership_id = w.teachers[0].id
    w.rooms[1].teacher_membership_id = None
    grade = await w.add(GradingScale(tenant_id=w.tenant.id, min_score=0, max_score=100, grade="F"))
    now = datetime.now(timezone.utc)
    population = []
    for index in range(10):
        room = int(index == 9)
        # The admin directory uses the persisted, renderable URL. Prefer it to
        # signing the same photo; never return the other classroom's URL.
        directory_urls = {
            4: "https://directory-media.invalid/student-photo.webp",
            5: "javascript:invalid",
            9: "https://directory-media.invalid/other-class.webp",
        }
        student, enrollment = await w.student(room, passport_photo_url=directory_urls.get(index))
        population.append(student.id)
        # One student has no row, and the other classroom has a locked zero too.
        if index == 1:
            continue
        locked = index != 2
        result = await w.add(
            StudentSubjectResult(
                tenant_id=w.tenant.id,
                student_id=student.id,
                class_id=w.rooms[room].id,
                subject_id=w.subject.id,
                teacher_membership_id=w.teachers[room].id,
                curriculum_subject_id=w.cs.id,
                teacher_assignment_id=w.teaching[room].id,
                student_enrollment_id=enrollment.id,
                academic_session_id=w.session.id,
                academic_term_id=w.term.id,
                assessment_scheme_id=w.scheme.id,
                grading_scale_id=grade.id if locked else None,
                grade="F" if locked else None,
                total_score=Decimal("0"),
                status=AcademicResultStatus.LOCKED if locked else AcademicResultStatus.DRAFT,
                recorded_by_actor_type="teacher",
                recorded_by_actor_id=w.teachers[room].id,
                submitted_at=now if locked else None,
                submitted_by_actor_type="teacher" if locked else None,
                submitted_by_actor_id=w.teachers[room].id if locked else None,
                approved_at=now if locked else None,
                approved_by_admin_id=w.admin.id if locked else None,
                locked_at=now if locked else None,
                locked_by_admin_id=w.admin.id if locked else None,
            )
        )
        await w.add(
            StudentAssessmentScore(
                tenant_id=w.tenant.id,
                student_subject_result_id=result.id,
                assessment_component_id=w.component.id,
                score=Decimal("0"),
            )
        )

    def portrait(student_id, object_key, *, current=True, purpose=MediaPurpose.STUDENT_PASSPORT):
        return MediaAsset(
            tenant_id=w.tenant.id,
            owner_type=MediaOwnerType.STUDENT,
            owner_id=student_id,
            purpose=purpose,
            visibility=MediaVisibility.PRIVATE,
            status=MediaStatus.ACTIVE if current else MediaStatus.REPLACED,
            bucket="synthetic",
            object_key=object_key,
            content_type="image/jpeg",
            size_bytes=10,
            is_current=current,
        )

    await w.add(portrait(population[0], "fixture/current"))
    await w.add(portrait(population[0], "fixture/replaced", current=False))
    await w.add(portrait(population[1], "fixture/no-marks"))
    await w.add(portrait(population[4], "fixture/directory-photo"))
    await w.add(portrait(population[3], "fixture/wrong-purpose", purpose=MediaPurpose.SCHOOL_LOGO))
    await w.add(portrait(population[9], "fixture/wrong-class"))
    await w.db.flush()

    async def signed_url(*, object_key, expires_in_seconds):
        return f"https://media.invalid/{object_key.rsplit('/', 1)[-1]}?ttl={expires_in_seconds}"

    sign = AsyncMock(side_effect=signed_url)
    monkeypatch.setattr(
        broadsheet_service, "get_media_storage", lambda: SimpleNamespace(create_signed_url=sign)
    )

    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(teacher_comment_router)
    actor = w.teachers[0]

    async def teacher():
        return actor

    async def database():
        yield w.db

    app.dependency_overrides[get_current_teacher] = teacher
    app.dependency_overrides[get_db] = database
    root = "/teachers/me/student-comments/broadsheet"
    scope = {
        "class_id": str(w.rooms[0].id),
        "academic_session_id": str(w.session.id),
        "academic_term_id": str(w.term.id),
    }
    sql = []

    def count_queries(_conn, _cursor, statement, _params, _context, _executemany):
        sql.append(statement.lstrip().split()[0].upper())

    event.listen(test_engine.sync_engine, "before_cursor_execute", count_queries)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for batch in [population[:1], population]:
                sql.clear()
                sign.reset_mock()
                response = await client.get(
                    root, params={**scope, "student_ids": [str(item) for item in batch]}
                )
                assert response.status_code == 200, response.text
                body = response.json()
                expected = {str(item) for item in batch} - {
                    str(population[index]) for index in [1, 2, 9]
                }
                assert {item["student_id"] for item in body["marks"]} == expected
                assert all(Decimal(item["score"]) == 0 for item in body["marks"])
                assert body["subjects"][0]["subject_id"] == str(w.subject.id)
                assert response.headers["cache-control"] == "private, no-store"
                urls = {str(population[0]): "https://media.invalid/current?ttl=300"}
                expected_calls = [call(object_key="fixture/current", expires_in_seconds=300)]
                if population[1] in batch:
                    urls[str(population[1])] = "https://media.invalid/no-marks?ttl=300"
                    expected_calls.append(
                        call(object_key="fixture/no-marks", expires_in_seconds=300)
                    )
                if population[4] in batch:
                    urls[str(population[4])] = "https://directory-media.invalid/student-photo.webp"
                assert body["student_photo_urls"] == urls
                assert sign.await_count == len(expected_calls)
                sign.assert_has_awaits(expected_calls, any_order=True)
                assert sql == ["SELECT", "SELECT", "WITH"]

            sql.clear()
            response = await client.get(f"{root}/{population[0]}", params=scope)
            assert response.status_code == 200, response.text
            subject = response.json()["results"][0]
            assert Decimal(subject["score"]) == 0
            assert Decimal(subject["components"][0]["score"]) == 0
            assert response.json()["passport_photo_url"] == "https://media.invalid/current?ttl=300"
            assert response.headers["cache-control"] == "private, no-store"
            assert sql == ["SELECT", "SELECT", "WITH"]
            directory_photo = await client.get(f"{root}/{population[4]}", params=scope)
            assert directory_photo.status_code == 200, directory_photo.text
            assert directory_photo.json()["passport_photo_url"] == (
                "https://directory-media.invalid/student-photo.webp"
            )
            for index in [1, 2]:
                response = await client.get(f"{root}/{population[index]}", params=scope)
                assert response.status_code == 200, response.text
                assert response.json()["results"] == []
                assert response.json()["passport_photo_url"] == (
                    "https://media.invalid/no-marks?ttl=300" if index == 1 else None
                )
            response = await client.get(f"{root}/{population[-1]}", params=scope)
            assert response.status_code == 404
            response = await client.get(
                f"{root}/{population[0]}",
                params={**scope, "academic_session_id": str(w.rooms[0].id)},
            )
            assert response.status_code == 404
            response = await client.get(
                root, params={**scope, "student_ids": [str(population[0])] * 51}
            )
            assert response.status_code == 422
            read = AsyncMock(return_value=(b"test photo", "image/jpeg"))
            monkeypatch.setattr(broadsheet_service, "read_report_media_asset", read)
            sql.clear()
            fallback = await client.get(
                f"{root}/passports",
                params={**scope, "student_ids": [str(population[i]) for i in (0, 1, 3, 9)]},
            )
            assert fallback.status_code == 200, fallback.text
            assert fallback.headers["cache-control"] == "private, no-store"
            assert fallback.json()["portrait_data_urls"] == {
                str(population[i]): "data:image/jpeg;base64,dGVzdCBwaG90bw==" for i in (0, 1)
            }
            assert read.await_count == 2
            assert sql == ["SELECT", "SELECT", "SELECT"]
            assert (
                await client.get(
                    f"{root}/passports",
                    params={**scope, "student_ids": [str(item) for item in population[:7]]},
                )
            ).status_code == 422
            actor = w.teachers[1]  # Subject assignments alone do not grant class-wide results.
            assert (await client.get(f"{root}/{population[0]}", params=scope)).status_code == 403
            assert (
                await client.get(
                    f"{root}/passports", params={**scope, "student_ids": [str(population[0])]}
                )
            ).status_code == 403
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", count_queries)
