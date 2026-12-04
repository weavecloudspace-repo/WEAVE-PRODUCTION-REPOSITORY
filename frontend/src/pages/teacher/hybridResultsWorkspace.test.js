import assert from "node:assert/strict";
import test from "node:test";

import { buildManualScores, resultReadiness } from "./resultsWorkspace.js";

const manual = { id: "ca1", name: "CA1", maximum_score: 50, is_examinable: false };
const hybrid = { id: "exam", name: "Examination", maximum_score: 50, is_examinable: true, is_hybrid: true };

test("theory is locked until this student's CBT score has synchronized", () => {
  const drafts = { "student:ca1": "12", "student:exam": "25" };
  const absent = buildManualScores("student", [manual, hybrid], drafts, null);
  assert.deepEqual(absent, [{ assessment_component_id: "ca1", score: 12 }]);
  const result = { components: [
    { assessment_component_id: "exam", cbt_score: 16, cbt_maximum_score: 20, theory_maximum_score: 30, is_complete: false },
  ] };
  assert.deepEqual(buildManualScores("student", [manual, hybrid], drafts, result), [
    { assessment_component_id: "ca1", score: 12 },
    { assessment_component_id: "exam", theory_score: 25 },
  ]);
  assert.throws(() => buildManualScores("student", [hybrid], { "student:exam": "31" }, result), /between 0 and 30/);
});

test("CBT zero is valid but hybrid remains incomplete until theory exists", () => {
  const record = { components: [
    { assessment_component_id: "ca1", score: 10 },
    { assessment_component_id: "exam", score: 0, is_complete: false },
  ] };
  assert.equal(resultReadiness([manual, hybrid], record).ready, false);
  record.components[1].is_complete = true;
  assert.equal(resultReadiness([manual, hybrid], record).ready, true);
});

test("only a confirmed split allows a theory score in the teacher payload", () => {
  const drafts = { "student:exam": "17" };
  const part = { assessment_component_id: "exam", cbt_score: 0, cbt_maximum_score: 50 };
  const result = { components: [part] };
  assert.deepEqual(buildManualScores("student", [hybrid], drafts, result), []);
  part.theory_maximum_score = "0.00";
  assert.deepEqual(buildManualScores("student", [hybrid], drafts, result), []);
  part.cbt_maximum_score = 20;
  part.theory_maximum_score = "30.00";
  assert.deepEqual(buildManualScores("student", [hybrid], drafts, result), [
    { assessment_component_id: "exam", theory_score: 17 },
  ]);
});

test("teacher save omits a TMA-managed zero without dropping other manual marks", () => {
  const other = { id: "ca2", name: "CA2", maximum_score: 10, is_examinable: false };
  const result = { components: [
    { assessment_component_id: "ca1", score: 0, is_tma_managed: true },
    { assessment_component_id: "ca2", score: 2, is_tma_managed: false },
  ] };
  for (const attemptedEdit of ["", "9"]) {
    assert.deepEqual(
      buildManualScores("student", [manual, other], { "student:ca1": attemptedEdit, "student:ca2": "4" }, result),
      [{ assessment_component_id: "ca2", score: 4 }],
    );
  }
});
