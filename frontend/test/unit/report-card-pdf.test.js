import assert from "node:assert/strict";
import test from "node:test";
import {
  canShareReportCardPdf,
  createReportCardPdfFile,
  isStandaloneReportContext,
} from "../../src/utils/reportCardPdf.js";

test("a PDF stays a private local File, not a navigable server URL", () => {
  const file = createReportCardPdfFile(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
  assert.equal(file.name, "weave-report-card.pdf");
  assert.equal(file.type, "application/pdf");
  assert.throws(() => createReportCardPdfFile(new Blob(["html"], { type: "text/html" })), /not available/);
  assert.throws(() => createReportCardPdfFile(new Blob([], { type: "application/pdf" })), /not available/);
});

test("sharing is offered only when this device supports the prepared file", () => {
  const file = createReportCardPdfFile(new Blob(["%PDF-1.4"], { type: "application/pdf" }));
  assert.equal(canShareReportCardPdf(file, {}), false);
  assert.equal(canShareReportCardPdf(file, { share() {}, canShare: () => false }), false);
  assert.equal(canShareReportCardPdf(file, { share() {}, canShare: ({ files }) => files[0] === file }), true);
});

test("disables reliance on print in both iOS and standard standalone contexts", () => {
  assert.equal(isStandaloneReportContext({ navigator: { standalone: true } }), true);
  assert.equal(isStandaloneReportContext({ matchMedia: () => ({ matches: true }) }), true);
  assert.equal(isStandaloneReportContext({ navigator: {} }), false);
});

test("the browser renderer uses the authorized snapshot and produces a paginated PDF", async () => {
  const { reportCardPdfDefinition, renderReportCardPdf } = await import("../../src/utils/renderReportCardPdf.js");
  const ca1 = { name: "CA1", code: "ca1", position: 1, score: 0, maximum_score: 20 };
  const exam = { name: "Examination", code: "exam", position: 2, score: "0.00", maximum_score: "80.00" };
  const snapshot = {
    school_name: "Example School",
    school_logo_url: "https://should-not-be-requested.example/logo.png",
    student_name: "Adébáyọ̀ Ọlá",
    status: "published",
    is_outdated: true,
    version: 3,
    class_teacher_comment: "Yorùbá: Ẹ̀kọ́",
    principal_comment: "<strong>Keep improving</strong>",
    lines: Array.from({ length: 65 }, (_, index) => ({
      subject_name: `Subject ${index + 1}`, components: index === 0 ? [exam, ca1] : [ca1], total_score: 0, grade: "F",
    })),
  };
  const definition = reportCardPdfDefinition(snapshot);
  const content = JSON.stringify(definition);
  const table = definition.content.find((item) => item.table).table;
  assert.deepEqual(table.body[0].map(({ text }) => text), ["Subject", "CA1", "Examination", "Total", "Grade", "Remark"]);
  assert.equal(table.body[1][1].text, "0/20");
  assert.equal(table.body[1][2].text, "0.00/80.00");
  assert.equal(table.body[2][2].text, "—");
  assert.match(content, /Version 3/);
  assert.match(content, /published · Outdated/);
  assert.match(content, /<strong>Keep improving<\/strong>/);
  assert.doesNotMatch(content, /should-not-be-requested/);
  const file = await renderReportCardPdf(snapshot);
  assert.equal(file.type, "application/pdf");
  const output = await file.text();
  assert.match(output, /^%PDF-/);
  assert.ok((output.match(/\/Type\s*\/Page\b/g) ?? []).length > 1, "large reports should span pages");
});

test("prepared PDF places the larger passport to the right of the school heading", async () => {
  const { reportCardPdfDefinition } = await import("../../src/utils/renderReportCardPdf.js");
  const report = reportCardPdfDefinition({}, { logo: "test-logo-bytes", passport: "test-passport-bytes" });
  const [header, details] = report.content;
  assert.equal(header.columns[0].image, "test-logo-bytes");
  assert.ok(Array.isArray(header.columns[1]));
  assert.equal(header.columns[2].image, "test-passport-bytes");
  assert.ok(header.columns[2].width > header.columns[0].width);
  assert.equal(details.columns.length, 2);
  assert.ok(details.columns.every(({ table }) => Boolean(table)));
  assert.equal(reportCardPdfDefinition({}, { passport: "test-passport-bytes" })
    .content[0].columns.at(-1).image, "test-passport-bytes");
});
test("prepared PDF retains both comments and omits signature lines", async () => {
  const { reportCardPdfDefinition } = await import("../../src/utils/renderReportCardPdf.js");
  const definition = reportCardPdfDefinition({ class_teacher_comment: "Good work.", principal_comment: "Keep it up." });
  const result = JSON.stringify(definition.content);
  assert.match(result, /Good work\./);
  assert.match(result, /Keep it up\./);
  assert.doesNotMatch(result, /(?:teacher|principal) signature|_{5,}/i);
});

test("the PDF keeps the stamp with its frozen date and identifies drafts", async () => {
  const { reportCardPdfDefinition, renderReportCardPdf } = await import("../../src/utils/renderReportCardPdf.js");
  const card = { has_school_stamp: true, status: "draft" };
  const stamp = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/aFYAAAAASUVORK5CYII=";
  assert.throws(() => reportCardPdfDefinition(card), /School stamp/);
  assert.match(JSON.stringify(reportCardPdfDefinition(card, { stamp })), /Date added on publication/);
  const issued = { ...card, status: "published", school_stamp_date: "2026-12-18" };
  const definition = reportCardPdfDefinition(issued, { stamp });
  assert.equal(definition.content.at(-1).unbreakable, true);
  const long = reportCardPdfDefinition({ ...issued, principal_comment: "A line\n".repeat(120) }, { stamp });
  assert.equal(long.content.at(-1).unbreakable, false);
  const block = definition.content.at(-1).columns[1].at(-1);
  assert.equal(block.unbreakable, true);
  assert.equal(block.stack[0].image, stamp);
  assert.equal(block.stack[1].text, "Published 18 December 2026");
  assert.equal((await renderReportCardPdf(issued, { stamp })).type, "application/pdf");
});
