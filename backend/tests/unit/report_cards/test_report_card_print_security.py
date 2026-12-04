import inspect
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from app.core.exceptions import BadRequestException, ForbiddenException
from app.modules.report_cards import router
from app.modules.report_cards.models import ReportCardStatus
from app.modules.report_cards.print_service import ReportCardPrintService
from app.modules.report_cards.repository import ReportCardRepository
from app.modules.report_cards.schemas import ReportCardPrincipalCommentUpdate
from app.modules.report_cards.service import ReportCardService
from app.tenant_management.repository import TenantRepository


def test_report_card_html_response_headers_prevent_sensitive_caching():
    headers = router.REPORT_CARD_HTML_HEADERS

    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in headers["Content-Security-Policy"]


def test_report_card_data_response_headers_prevent_sensitive_caching():
    headers = router.REPORT_CARD_DATA_HEADERS

    assert headers["Cache-Control"] == "no-store"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Referrer-Policy"] == "no-referrer"


def test_canonical_report_card_template_is_print_safe_and_excludes_signatures():
    source = inspect.getsource(ReportCardPrintService.render_html)

    assert "onclick=" not in source
    assert "document.write" not in source
    assert "dangerouslySetInnerHTML" not in source
    assert "signature" not in source.lower()
    assert "Admission number" in source
    assert "Overall performance" in source
    assert "Class teacher's comment" in source
    assert "Principal's comment" in source
    assert "<th>Teacher</th>" in source
    assert "weave-email-icon.png" in source


@pytest.mark.asyncio
async def test_published_report_card_principal_comment_is_immutable(monkeypatch):
    card = SimpleNamespace(
        id=uuid4(),
        tenant_id=uuid4(),
        status=ReportCardStatus.PUBLISHED,
        superseded_at=None,
    )
    actor = SimpleNamespace(id=uuid4(), tenant_id=card.tenant_id)
    monkeypatch.setattr(
        ReportCardRepository,
        "get_by_id",
        AsyncMock(return_value=card),
    )

    with pytest.raises(BadRequestException, match="Published report revisions are immutable"):
        await ReportCardService.update_principal_comment(
            SimpleNamespace(),
            actor,
            card.id,
            ReportCardPrincipalCommentUpdate(principal_comment="Updated principal comment"),
        )


@pytest.mark.asyncio
async def test_print_uses_stored_report_snapshot_instead_of_live_class_configuration(monkeypatch):
    tenant_id = uuid4()
    card_id = uuid4()
    now = datetime.now(timezone.utc)
    actor = SimpleNamespace(id=uuid4(), tenant_id=tenant_id)
    db = SimpleNamespace()
    test_component_id = uuid4()
    exam_component_id = uuid4()

    def mark(component_id, name, position, score):
        return SimpleNamespace(
            assessment_component_id=component_id, name=name, position=position, score=Decimal(score)
        )

    def line(subject, score, parts):
        return SimpleNamespace(
            subject_name=subject,
            subject_code=None,
            teacher_name=None,
            grade="A",
            remark=None,
            total_score=Decimal(score),
            components=parts,
        )

    snapshot = SimpleNamespace(
        id=card_id,
        tenant_id=tenant_id,
        student_id=uuid4(),
        student_name="Ada Student",
        admission_number="STD-001",
        student_passport_photo_url="https://example.invalid/photo.jpg?a=1&b=2",
        class_name="SS1",
        class_arm="C",
        department_name="Science",
        class_teacher_name="Snapshot Teacher",
        academic_session_name="2026/2027",
        academic_term_name="FIRST",
        total_score=Decimal("180"),
        average_score=Decimal("90"),
        position=1,
        position_out_of=30,
        class_teacher_comment="Excellent consistency.",
        principal_comment="Outstanding performance.",
        version=2,
        status=ReportCardStatus.PUBLISHED,
        published_at=now,
        lines=[
            line("Mathematics", "50", [mark(exam_component_id, "Exam", 2, "50")]),
            line(
                "English",
                "40",
                [
                    mark(test_component_id, "CA 1", 1, "0"),
                    mark(exam_component_id, "Exam", 2, "40"),
                ],
            ),
        ],
    )
    tenant = SimpleNamespace(
        school_name="Snapshot School",
        address="Lagos",
        phone="08000000000",
        email="school@example.com",
        logo_url="https://example.invalid/logo.png",
    )

    monkeypatch.setattr(
        ReportCardService,
        "get",
        AsyncMock(return_value=snapshot),
    )
    monkeypatch.setattr(
        TenantRepository,
        "get_by_id",
        AsyncMock(return_value=tenant),
    )

    html = await ReportCardPrintService.render_html(db, actor, card_id)

    assert "SS1 C" in html
    assert "Excellent consistency." in html
    assert "Outstanding performance." in html
    assert "2026/2027" in html
    assert "Snapshot Teacher" in html
    assert 'src="https://example.invalid/photo.jpg?a=1&amp;b=2"' in html
    assert 'src="https://example.invalid/logo.png"' in html
    header = html.split('<header class="school-header">', 1)[1].split("</header>", 1)[0]
    assert header.index('class="school-logo"') < header.index('class="school-heading"')
    assert header.index('class="school-heading"') < header.index('class="student-photo"')
    student_panel = html.split('<section class="student-panel">', 1)[1].split("</section>", 1)[0]
    assert 'class="student-photo"' not in student_panel
    assert "<th scope='col'>CA 1</th><th scope='col'>Exam</th>" in html
    assert "Mathematics</td><td></td><td>—</td><td>50</td>" in html
    assert "English</td><td></td><td>0</td><td>40</td>" in html
    ReportCardService.get.assert_awaited_once_with(db, actor, card_id)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("data:image/svg+xml,<svg/>", None),
        ("//example.invalid/portrait.png", None),
        ("https://u:p@example.invalid/portrait.png", None),
        ("javascript:alert(1)", None),
        ("/media/photo.png", "/media/photo.png"),
        ("https://example.invalid/portrait.png", "https://example.invalid/portrait.png"),
    ],
)
def test_print_only_accepts_renderable_image_urls(value, expected):
    assert ReportCardPrintService._image_url(value) == expected


@pytest.mark.asyncio
async def test_parent_native_print_rejects_mismatched_child_before_branding(monkeypatch):
    actor = SimpleNamespace(tenant_id=uuid4())
    db, card_id = object(), uuid4()
    lookup = AsyncMock(return_value=SimpleNamespace(student_id=uuid4()))
    branding = AsyncMock()
    monkeypatch.setattr(ReportCardService, "get", lookup)
    monkeypatch.setattr(TenantRepository, "get_by_id", branding)

    with pytest.raises(ForbiddenException, match="does not belong to this child"):
        await router.print_child_report_card(uuid4(), card_id, db, actor)

    lookup.assert_awaited_once_with(db, actor, card_id)
    branding.assert_not_awaited()
