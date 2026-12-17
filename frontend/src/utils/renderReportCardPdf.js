import {
  assessmentColumnGroups,
  buildAssessmentMatrix,
  formatAssessmentCell,
} from "./assessmentMatrix.js";
import { stampCaption } from "./schoolStamp.js";
import { cleanText } from "./academicDashboard.js";
import { reportCardIdentity } from "./reportCardIdentity.js";
import { formatScoreWithMaximum, reportLineMaximum } from "./scoreDisplay.js";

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

function identityGroup(group) {
  return {
    width: "*",
    table: {
      widths: ["43%", "*"],
      dontBreakRows: true,
      body: group.map(({ label, value }) => [
        { text: label, bold: true, fontSize: 8, color: muted, fillColor: "#F3F4F6" },
        { text: text(value), fontSize: 8.5 },
      ]),
    },
    layout: {
      hLineWidth: () => 0.5,
      vLineWidth: () => 0.5,
      hLineColor: () => "#D1D5DB",
      vLineColor: () => "#D1D5DB",
      paddingLeft: () => 5,
      paddingRight: () => 5,
      paddingTop: () => 5,
      paddingBottom: () => 5,
    },
  };
}

function subjectTable({ columns, rows }, padding) {
  const head = (value, alignment = "left") => ({ text: text(value), bold: true, alignment });
  const mark = (value, bold = false) => ({ text: text(value), alignment: "right", bold });
  return {
    table: {
      headerRows: 1,
      dontBreakRows: true,
      widths: ["23%", ...columns.map(() => `${Math.min(14, 47 / columns.length)}%`), "13%", "7%", "*"],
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
          mark(formatScoreWithMaximum(line.total_score, reportLineMaximum(line)), true),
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
      paddingTop: () => padding,
      paddingBottom: () => padding,
    },
  };
}

export function reportCardPdfDefinition(card, { logo, passport, stamp } = {}) {
  if (card.has_school_stamp && !stamp) throw new Error("School stamp is unavailable.");
  const matrix = buildAssessmentMatrix(Array.isArray(card.lines) ? card.lines : []);
  const groups = assessmentColumnGroups(matrix);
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
        unbreakable: true,
        columnGap: 12,
        columns: [
          ...(logo ? [{ width: 48, image: logo, fit: [48, 48] }] : []),
          [
            { text: "TERMLY ACADEMIC REPORT", color: muted, fontSize: 8, bold: true, characterSpacing: 0.65 },
            { text: text(card.school_name, "School report card"), style: "title" },
            ...(card.school_address ? [{ text: text(card.school_address), color: muted }] : []),
            { text: text(period), color: muted, margin: [0, 4, 0, 0] },
            { text: text(status), bold: true, color: muted, fontSize: 8, margin: [0, 4, 0, 0] },
          ],
          ...(passport ? [{ width: 64, image: passport, fit: [64, 80] }] : []),
        ],
      },
      {
        unbreakable: true,
        columnGap: 10,
        margin: [0, 16, 0, 3],
        columns: reportCardIdentity(card).map(identityGroup),
      },
      { text: "Subject marks", style: "section" },
      ...(matrix.rows.length
        ? groups.flatMap((group, i) => [
            ...(i ? [{ text: "Subject marks (continued)", style: "section" }] : []),
            subjectTable(group, card.has_school_stamp ? 4 : 6),
          ])
        : [{ text: "No subject marks on this report." }]),
      {
        // Keep ordinary comments with the stamp. Long comments must still be able to flow.
        unbreakable: Boolean(card.has_school_stamp) && [card.class_teacher_comment, card.principal_comment]
          .every((value) => !value || (value.length <= 600 && value.split("\n").length <= 10)),
        columnGap: 18,
        margin: [0, 2, 0, 0],
        columns: [
          [{ text: "Class teacher comment", style: "section" }, { text: text(card.class_teacher_comment, "No comment recorded.") }],
          [
            { text: "Principal comment", style: "section" },
            { text: text(card.principal_comment, "No comment recorded.") },
            ...(card.has_school_stamp ? [{
              unbreakable: true,
              alignment: "center",
              stack: [
                { image: stamp, fit: [136, 76], margin: [0, 9, 0, 4] },
                { text: stampCaption(card.school_stamp_date), bold: true, fontSize: 10 },
              ],
            }] : []),
          ],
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

export async function renderReportCardPdf(card, images) {
  const pdfMake = await getRenderer();
  // The renderer receives local image bytes, never a URL or executable markup.
  return pdfMake.createPdf(reportCardPdfDefinition(card, images)).getBlob();
}
