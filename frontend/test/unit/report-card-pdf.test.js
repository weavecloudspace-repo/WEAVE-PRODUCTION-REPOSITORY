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
  const mark = { name: "CA1", score: 0, maximum_score: 20 };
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
      subject_name: `Subject ${index + 1}`, components: [mark], total_score: 0, grade: "F",
    })),
  };
  const definition = reportCardPdfDefinition(snapshot);
  const content = JSON.stringify(definition);
  assert.match(content, /CA1: 0 \/ 20/);
  assert.match(content, /published \| Version 3 \| Outdated/);
  assert.match(content, /<strong>Keep improving<\/strong>/);
  assert.doesNotMatch(content, /should-not-be-requested/);
  const file = await renderReportCardPdf(snapshot);
  assert.equal(file.type, "application/pdf");
  const output = await file.text();
  assert.match(output, /^%PDF-/);
  assert.ok((output.match(/\/Type\s*\/Page\b/g) ?? []).length > 1, "large reports should span pages");
});
