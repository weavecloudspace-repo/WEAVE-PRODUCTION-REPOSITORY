const ink = "#14213D";

function text(value, fallback = "—") {
  if (value == null || value === "") return fallback;
  return String(value).replace(/[\u0000-\u0008\u000b-\u001f\u007f]/gu, " ");
}

function labelValue(label, value) {
  return { text: [{ text: `${label}: `, bold: true }, text(value)], margin: [0, 0, 0, 3] };
}

function resultRow(line) {
  return [
    [text(line.subject_name), ...(line.teacher_name ? [{ text: text(line.teacher_name), color: "#475569" }] : [])],
    (line.components || []).map((component) =>
      `${text(component.name, "Assessment")}: ${text(component.score)} / ${text(component.maximum_score)}`,
    ).join("\n") || "—",
    [`Total: ${text(line.total_score)}`, `Grade: ${text(line.grade)}`, ...(line.remark ? [text(line.remark)] : [])],
  ];
}

export function reportCardPdfDefinition(card) {
  const contact = [card.school_address, card.school_phone, card.school_email].filter(Boolean).map((value) => text(value)).join("  |  ");
  const className = [card.class_name, card.class_arm].filter(Boolean).join(" ");
  const classLabel = [className, card.department_name].filter(Boolean).join(" / ");
  const position = card.position == null ? null : card.position_out_of == null
    ? card.position
    : `${card.position} of ${card.position_out_of}`;
  const status = `${text(card.status)} | Version ${card.version ?? 1}${card.is_outdated ? " | Outdated" : ""}`;
  const results = Array.isArray(card.lines) ? card.lines : [];

  return {
    pageSize: "A4",
    pageMargins: [36, 36, 36, 44],
    info: { title: "Student Report Card", author: "Weave" },
    defaultStyle: { font: "Roboto", fontSize: 9, color: ink, lineHeight: 1.18 },
    styles: {
      title: { fontSize: 20, bold: true, margin: [0, 0, 0, 4] },
      heading: { fontSize: 12, bold: true, margin: [0, 12, 0, 5] },
    },
    footer: (page, pages) => ({ text: `Page ${page} of ${pages}`, alignment: "right", margin: [36, 12, 36, 0], fontSize: 8 }),
    content: [
      { text: text(card.school_name, "Weave School"), style: "title" },
      { text: "Student Report Card", fontSize: 12, bold: true, margin: [0, 0, 0, 6] },
      ...(contact ? [{ text: contact, margin: [0, 0, 0, 7] }] : []),
      {
        columns: [
          [labelValue("Student", card.student_name), labelValue("Admission number", card.admission_number),
            labelValue("Class", classLabel), labelValue("Class teacher", card.class_teacher_name)],
          [labelValue("Academic session", card.academic_session_name), labelValue("Academic term", card.academic_term_name),
            labelValue("Total score", card.total_score), labelValue("Average", card.average_score == null ? null : `${card.average_score}%`),
            labelValue("Position", position), labelValue("Report status", status)],
        ],
        columnGap: 15,
        margin: [0, 7, 0, 0],
      },
      { text: "Subject results", style: "heading" },
      results.length ? {
        table: {
          headerRows: 1,
          widths: ["28%", "46%", "*"],
          body: [
            ["Subject", "Assessment scores", "Result"].map((title) => ({ text: title, bold: true, color: "#FFFFFF" })),
            ...results.map(resultRow),
          ],
        },
        layout: {
          fillColor: (row) => row === 0 ? ink : row % 2 ? "#FFFFFF" : "#EFF4FA",
          hLineWidth: () => 0,
          vLineWidth: () => 0,
          paddingLeft: () => 8,
          paddingRight: () => 8,
          paddingTop: () => 6,
          paddingBottom: () => 6,
        },
      } : { text: "No subject results recorded." },
      { text: "Class teacher’s comment", style: "heading" },
      { text: text(card.class_teacher_comment, "No comment recorded.") },
      { text: "Principal’s comment", style: "heading" },
      { text: text(card.principal_comment, "No comment recorded.") },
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
