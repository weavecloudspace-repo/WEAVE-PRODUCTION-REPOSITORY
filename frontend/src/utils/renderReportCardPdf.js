import {
  assessmentColumnGroups,
  buildAssessmentMatrix,
  formatAssessmentCell,
} from "./assessmentMatrix.js";
import { cleanText } from "./academicDashboard.js";

const ink = "#171717";
const muted = "#525252";

function text(value, fallback = "—") {
  if (value == null || value === "") return fallback;
  // Render only printable text, retaining tabs and line feeds in comments.
  return Array.from(String(value), (character) => {
    const code = character.codePointAt(0);
    return (code < 32 && code !== 9 && code !== 10) || code === 127 ? " " : character;
  }).join("");
}

function datum(label, value) {
  return {
    stack: [{ text: label, color: muted, fontSize: 8, bold: true }, { text: text(value), bold: true }],
    margin: [0, 0, 0, 8],
  };
}

function subjectTable({ columns, rows }) {
  const head = (value, alignment = "left") => ({ text: text(value), bold: true, alignment });
  const mark = (value, bold = false) => ({ text: text(value), alignment: "right", bold });
  return {
    table: {
      headerRows: 1,
      dontBreakRows: true,
      widths: ["23%", ...columns.map(() => `${Math.min(14, 51 / columns.length)}%`), "9%", "7%", "*"],
      body: [
        [head("Subject"), ...columns.map(({ label }) => head(cleanText(label), "right")),
          head("Total", "right"), head("Grade", "center"), head("Remark")],
        ...rows.map(({ line, cells }) => [
          {
            stack: [
              { text: text(cleanText(line.subject_name, "Subject")), bold: true },
              ...(line.teacher_name ? [{ text: text(line.teacher_name), color: muted, fontSize: 8 }] : []),
            ],
          },
          ...cells.map((cell) => mark(formatAssessmentCell(cell))),
          mark(line.total_score, true),
          { text: text(line.grade), alignment: "center" },
          { text: text(line.remark) },
        ]),
      ],
    },
    layout: {
      fillColor: (row) => row === 0 ? "#F3F4F6" : "#FFFFFF",
      hLineWidth: (row) => row === 0 ? 0 : 0.5,
      hLineColor: () => "#D1D5DB",
      vLineWidth: () => 0,
      paddingLeft: () => 5,
      paddingRight: () => 5,
      paddingTop: () => 6,
      paddingBottom: () => 6,
    },
  };
}

export function reportCardPdfDefinition(card) {
  const matrix = buildAssessmentMatrix(Array.isArray(card.lines) ? card.lines : []);
  const groups = assessmentColumnGroups(matrix);
  const classLabel = [card.class_name, card.class_arm].filter(Boolean).join(" ");
  const position = card.position == null ? null : formatAssessmentCell({ score: card.position, maximum: card.position_out_of });
  const period = `${cleanText(card.academic_session_name, "Session")} · ${cleanText(card.academic_term_name, "Term")} · Version ${card.version ?? 1}`;
  const status = `${cleanText(card.status)}${card.is_outdated ? " · Outdated" : ""}`;

  return {
    pageSize: "A4",
    pageMargins: [36, 36, 36, 44],
    info: { title: "Student Report Card", author: "Weave" },
    defaultStyle: { font: "Roboto", fontSize: 9, color: ink, lineHeight: 1.14 },
    styles: {
      title: { fontSize: 20, bold: true, margin: [0, 4, 0, 3] },
      section: { fontSize: 11, bold: true, margin: [0, 12, 0, 6] },
    },
    footer: (page, pages) => ({ text: `Page ${page} of ${pages}`, alignment: "right", margin: [36, 12, 36, 0], fontSize: 8, color: muted }),
    content: [
      {
        columns: [
          [
            { text: "TERMLY ACADEMIC REPORT", color: muted, fontSize: 8, bold: true, characterSpacing: 0.65 },
            { text: text(card.school_name, "School report card"), style: "title" },
            ...(card.school_address ? [{ text: text(card.school_address), color: muted }] : []),
            { text: text(period), color: muted, margin: [0, 4, 0, 0] },
          ],
          { width: "auto", text: text(status), alignment: "right", bold: true, color: muted, fontSize: 8 },
        ],
      },
      {
        columnGap: 12,
        margin: [0, 16, 0, 3],
        columns: [
          [datum("Student", card.student_name), datum("Average", card.average_score == null ? null : `${card.average_score}%`)],
          [datum("Admission number", card.admission_number), datum("Total score", card.total_score)],
          [datum("Class", classLabel), datum("Class position", position)],
          [datum("Department", card.department_name || "General"), datum("Class teacher", card.class_teacher_name)],
        ],
      },
      { text: "Subject marks", style: "section" },
      ...(matrix.rows.length
        ? groups.flatMap((group, i) => [
            ...(i ? [{ text: "Subject marks (continued)", style: "section" }] : []),
            subjectTable(group),
          ])
        : [{ text: "No subject marks on this report." }]),
      {
        columnGap: 18,
        margin: [0, 2, 0, 0],
        columns: [
          [{ text: "Class teacher comment", style: "section" }, { text: text(card.class_teacher_comment, "No comment recorded.") }],
          [{ text: "Principal comment", style: "section" }, { text: text(card.principal_comment, "No comment recorded.") }],
        ],
      },
      {
        unbreakable: true,
        margin: [0, 24, 0, 0],
        columnGap: 24,
        columns: [
          { text: "_______________________________\nClass teacher signature", alignment: "center" },
          { text: "_______________________________\nPrincipal signature", alignment: "center" },
        ],
      },
    ],
  };
}

let renderer;

async function getRenderer() {
  if (!renderer) {
    renderer = Promise.all([
      import("pdfmake/build/pdfmake.min.js"),
      import("pdfmake/build/vfs_fonts.js"),
    ]).then(([pdf, fonts]) => {
      const pdfMake = pdf.default;
      pdfMake.addVirtualFileSystem(fonts.default);
      return pdfMake;
    }).catch((error) => {
      renderer = null;
      throw error;
    });
  }
  return renderer;
}

export async function renderReportCardPdf(card) {
  const pdfMake = await getRenderer();
  // Already authorized preview fields are plain text. No URLs, markup, or image fetches.
  return pdfMake.createPdf(reportCardPdfDefinition(card)).getBlob();
}
