import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";

const source = readFileSync(
  new URL("../../src/features/academic-admin/ResultsWorkspace.jsx", import.meta.url),
  "utf8",
);

test("the admin result inspector stacks assessments without a horizontal table", () => {
  const inspector = source.slice(source.indexOf("function ResultInspector("));
  assert.match(inspector, /buildAssessmentMatrix\(\[item\]\)/);
  assert.match(inspector, /<dl\b/);
  assert.match(inspector, /columns\.map/);
  assert.match(inspector, /renderInspectorAssessment\(rows\[0\]\.cells\[index\]\)/);
  assert.match(inspector, /label="Total"/);
  assert.match(inspector, /label="Grade"/);
  assert.doesNotMatch(inspector, /AssessmentResultTable|overflow-x|whitespace-nowrap/);
});

test("the stacked scores keep hybrid breakdowns, TMA labels, and result actions", () => {
  const details = source.slice(source.indexOf("function renderInspectorAssessment("));
  assert.match(details, /CBT: /);
  assert.match(details, /Theory: /);
  assert.match(details, /Graded by TMA/);
  assert.match(details, /\{actions\}/);
  assert.match(details, /<dt\b/);
  assert.match(details, /<dd\b/);
});
