"""Render a printable report-card snapshot without loading external assets."""

from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    KeepTogether,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.modules.report_cards.schemas import ReportCardResponse

_FONT_PATH = Path("/usr/share/fonts/truetype/dejavu")
_FONT_INIT_LOCK = Lock()


@lru_cache(maxsize=1)
def _register_fonts() -> None:
    regular = _FONT_PATH / "DejaVuSans.ttf"
    bold = _FONT_PATH / "DejaVuSans-Bold.ttf"
    if not regular.is_file() or not bold.is_file():
        # Docker includes DejaVu for extended Latin names; keep local/test
        # installs usable when Linux system fonts are unavailable.
        bundled = Path(reportlab.__file__).parent / "fonts"
        regular, bold = bundled / "Vera.ttf", bundled / "VeraBd.ttf"
    pdfmetrics.registerFont(TTFont("WeaveReport", str(regular)))
    pdfmetrics.registerFont(TTFont("WeaveReportBold", str(bold)))


def _paragraph(value: str, style: ParagraphStyle) -> Paragraph:
    # ReportLab Paragraph treats markup as commands (including image loads).
    # Escape every stored value; non-printable input is not part of the PDF.
    plain = "".join(char for char in value if char.isprintable() or char == "\n")
    return Paragraph(escape(plain).replace("\n", "<br/>"), style)


def render_report_card_pdf(card: ReportCardResponse) -> bytes:
    with _FONT_INIT_LOCK:
        _register_fonts()
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        topMargin=40,
        bottomMargin=46,
        leftMargin=40,
        rightMargin=40,
        title="Student Report Card",
    )
    navy = colors.HexColor("#14213D")
    body = ParagraphStyle("Body", fontName="WeaveReport", fontSize=9, leading=14, textColor=navy)
    heading = ParagraphStyle(
        "Heading",
        parent=body,
        fontName="WeaveReportBold",
        fontSize=12,
        leading=17,
        keepWithNext=True,
    )
    title = ParagraphStyle("Title", parent=heading, fontSize=19, leading=24)
    header = ParagraphStyle("TableHeader", parent=heading, fontSize=9, textColor=colors.white)
    story = [
        _paragraph(card.school_name or "Weave School", title),
        _paragraph("Student Report Card", heading),
    ]
    if contact := " | ".join(
        field for field in (card.school_address, card.school_phone, card.school_email) if field
    ):
        story.append(_paragraph(contact, body))
    story.append(Spacer(1, 13))
    class_label = " ".join(value for value in (card.class_name, card.class_arm) if value)
    if card.department_name:
        class_label = " / ".join(filter(None, (class_label, card.department_name)))
    for label, value in (
        ("Student", card.student_name),
        ("Admission number", card.admission_number),
        ("Class", class_label),
        ("Class teacher", card.class_teacher_name),
        ("Academic session", card.academic_session_name),
        ("Academic term", card.academic_term_name),
        ("Total score", str(card.total_score)),
        ("Overall performance", f"{card.average_score}%"),
        (
            "Position",
            (
                f"{card.position} of {card.position_out_of}"
                if card.position_out_of is not None
                else str(card.position)
            )
            if card.position is not None
            else None,
        ),
        (
            "Report status",
            f"{card.status} | Version {card.version}" + (" | Outdated" if card.is_outdated else ""),
        ),
    ):
        if value:
            story.append(_paragraph(f"{label}: {value}", body))
    story.extend([Spacer(1, 15), _paragraph("Subject results", heading)])

    if card.lines:
        rows = [[_paragraph(label, header) for label in ("Subject", "Assessment scores", "Result")]]
        for line in card.lines:
            subject = line.subject_name
            if line.teacher_name:
                subject += f"\nTeacher: {line.teacher_name}"
            assessments = "\n".join(
                f"{component.name}: {component.score} / {component.maximum_score}"
                for component in line.components
            )
            result = f"Total: {line.total_score}\nGrade: {line.grade}"
            if line.remark:
                result += f"\n{line.remark}"
            rows.append(
                [_paragraph(value or "—", body) for value in (subject, assessments, result)]
            )
        table = LongTable(
            rows,
            colWidths=[doc.width * 0.31, doc.width * 0.42, doc.width * 0.27],
            repeatRows=1,
            splitInRow=1,
        )
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), navy),
                    (
                        "ROWBACKGROUNDS",
                        (0, 1),
                        (-1, -1),
                        [colors.white, colors.HexColor("#EFF4FA")],
                    ),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.append(table)
    else:
        story.append(_paragraph("No subject results recorded.", body))

    for label, value in (
        ("Class teacher's comment", card.class_teacher_comment),
        ("Principal's comment", card.principal_comment),
    ):
        story.extend([Spacer(1, 14), _paragraph(label, heading), _paragraph(value or "—", body)])

    signature_style = ParagraphStyle("Signature", parent=body, alignment=1)
    signature_width = (doc.width - 80) / 2
    signatures = Table(
        [
            [
                _paragraph("Class teacher signature", signature_style),
                "",
                _paragraph("Principal signature", signature_style),
            ]
        ],
        colWidths=[signature_width, 68, signature_width],
    )
    signatures.setStyle(
        TableStyle(
            [
                ("LINEABOVE", (0, 0), (0, 0), 0.5, navy),
                ("LINEABOVE", (2, 0), (2, 0), 0.5, navy),
            ]
        )
    )
    story.append(KeepTogether([Spacer(1, 28), signatures]))

    def footer(canvas, document):
        canvas.setFont("WeaveReport", 8)
        canvas.setFillColor(navy)
        canvas.drawRightString(A4[0] - doc.rightMargin, 29, f"Page {document.page}")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
