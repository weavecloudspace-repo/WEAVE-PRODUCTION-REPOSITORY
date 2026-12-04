import re
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.core.dependencies.db import get_db
from app.core.dependencies.route_guards import (
    get_current_onboarded_student,
    get_current_parent,
    get_current_tenant_admin,
)
from app.core.exceptions import AppException, NotFoundException
from app.modules.report_cards import router
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.pdf_service import render_report_card_pdf
from app.modules.report_cards.schemas import (
    ReportCardResponse,
    ReportCardSubjectComponentResponse,
    ReportCardSubjectLineResponse,
)
from app.modules.report_cards.service import ReportCardService
from app.tenant_management.repository import TenantRepository


@pytest.fixture
def snapshot():
    now = datetime.now(UTC)
    return ReportCardResponse(
        id=uuid4(),
        tenant_id=uuid4(),
        student_id=uuid4(),
        student_name="Adéọlá Student",
        admission_number="TEST-01",
        class_name="JSS1",
        academic_session_id=uuid4(),
        academic_term_id=uuid4(),
        academic_session_name="2026/2027",
        academic_term_name="First",
        school_name="Example School",
        school_logo_url="https://example.invalid/logo.png",
        student_passport_photo_url="https://example.invalid/private.jpg",
        total_score=Decimal("75.50"),
        average_score=Decimal("75.50"),
        class_teacher_comment='Steady progress. <img src="never-read-this.png"/>',
        principal_comment="Keep up the good work.",
        status=ReportCardStatus.PUBLISHED,
        created_at=now,
        updated_at=now,
        lines=[
            ReportCardSubjectLineResponse(
                id=uuid4(),
                subject_id=uuid4(),
                subject_name="English",
                grade="A",
                total_score=Decimal("75.50"),
                components=[
                    ReportCardSubjectComponentResponse(
                        assessment_component_id=uuid4(),
                        name="Exam",
                        position=1,
                        maximum_score=Decimal("100"),
                        score=Decimal("75.50"),
                    ),
                ],
            ),
        ],
    )


def test_pdf_paginates_snapshot_and_treats_comments_as_plain_text(snapshot):
    snapshot.lines = snapshot.lines * 45
    content = render_report_card_pdf(snapshot)

    assert content.startswith(b"%PDF-")
    assert content.rstrip().endswith(b"%%EOF")
    assert len(re.findall(rb"/Type\s*/Page\b", content)) > 1
    assert b"/Subtype /Image" not in content


@pytest.fixture
def client_setup(monkeypatch, snapshot):
    app = FastAPI()
    actors = [SimpleNamespace(id=uuid4(), tenant_id=snapshot.tenant_id) for _ in range(3)]
    db = object()
    app.dependency_overrides[get_db] = lambda: db
    for api_router, guard, actor in zip(
        (router.tenant_admin_router, router.student_router, router.parent_router),
        (get_current_tenant_admin, get_current_onboarded_student, get_current_parent),
        actors,
        strict=True,
    ):
        app.include_router(api_router)
        app.dependency_overrides[guard] = lambda actor=actor: actor

    @app.exception_handler(AppException)
    async def handle_app_exception(_request, exc):
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    lookup = AsyncMock(return_value=snapshot)
    monkeypatch.setattr(ReportCardService, "get", lookup)
    monkeypatch.setattr(TenantRepository, "get_by_id", AsyncMock(return_value=None))
    return TestClient(app), db, actors, lookup


@pytest.mark.parametrize(
    ("actor_index", "base"),
    [
        (0, "/tenant-admin/academic/report-cards"),
        (1, "/students/me/academic/report-cards"),
        (2, "/parents/me/children/{student_id}/academic/report-cards"),
    ],
)
def test_pdf_endpoints_delegate_authorization_and_return_no_store_attachment(
    client_setup,
    snapshot,
    actor_index,
    base,
):
    client, db, actors, lookup = client_setup
    url = base.format(student_id=snapshot.student_id) + f"/{snapshot.id}/pdf"
    response = client.get(url)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert (
        response.headers["content-disposition"]
        == f'attachment; filename="report-card-{snapshot.id}.pdf"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.content.startswith(b"%PDF-")
    lookup.assert_awaited_once_with(db, actors[actor_index], snapshot.id)

    lookup.side_effect = NotFoundException("Report card not found.")
    assert client.get(url).status_code == 404


def test_parent_pdf_rejects_url_for_a_different_child(client_setup, snapshot):
    client, _, _, _ = client_setup
    response = client.get(f"/parents/me/children/{uuid4()}/academic/report-cards/{snapshot.id}/pdf")
    assert response.status_code == 403
    assert response.headers["content-type"] == "application/json"
