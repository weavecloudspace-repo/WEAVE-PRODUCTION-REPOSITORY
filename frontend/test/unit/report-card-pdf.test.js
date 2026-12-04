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
