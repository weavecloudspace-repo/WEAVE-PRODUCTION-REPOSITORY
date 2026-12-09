import assert from "node:assert/strict";
import test from "node:test";

import { buildManualScores, editableResultComponents, hasUnsavedResultScores, resultReadiness } from "./resultsWorkspace.js";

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

test("fully automated rows have no editable components or unsaved scores", () => {
  const ca2 = { id: "ca2", is_examinable: true, maximum_score: 20 };
  const result = { status: "draft", components: [
    { assessment_component_id: "ca1", score: 0, is_tma_managed: true },
    { assessment_component_id: "ca2", score: 14 },
    { assessment_component_id: "exam", cbt_score: 40, cbt_maximum_score: 50, theory_maximum_score: 0 },
  ] };
  const components = [manual, ca2, hybrid];
  const drafts = { "student:ca1": "9", "student:exam": "20" };
  assert.deepEqual(editableResultComponents(components, result), []);
  assert.equal(hasUnsavedResultScores("student", components, drafts, result), false);
  assert.deepEqual(buildManualScores("student", components, drafts, result), []);
});

test("manual score changes enable save, including zero and clearing an existing score", () => {
  const result = { status: "draft", components: [{ assessment_component_id: "ca1", score: "9.50" }] };
  assert.deepEqual(editableResultComponents([manual], result), [manual]);
  for (const value of ["9.5", "9.50", 9.5]) {
    assert.equal(hasUnsavedResultScores("student", [manual], { "student:ca1": value }, result), false);
  }
  for (const value of ["0", "", "10"]) {
    assert.equal(hasUnsavedResultScores("student", [manual], { "student:ca1": value }, result), true);
  }
  assert.equal(hasUnsavedResultScores("student", [manual], {}, result), false);
  assert.equal(hasUnsavedResultScores("student", [manual], {}, null), false);
  assert.equal(hasUnsavedResultScores("student", [manual], { "student:ca1": "0" }, null), true);
});

test("pending CBT and non-draft rows cannot save; confirmed split theory can", () => {
  const part = { assessment_component_id: "exam", cbt_score: 0, cbt_maximum_score: 20, theory_maximum_score: 30, theory_score: 12 };
  const drafts = { "student:exam": "15", "student:ca1": "5" };
  assert.deepEqual(editableResultComponents([hybrid], null), []);
  assert.equal(hasUnsavedResultScores("student", [hybrid], drafts, { status: "draft", components: [part] }), true);
  assert.equal(hasUnsavedResultScores("student", [hybrid], { "student:exam": "12.00" }, { status: "draft", components: [part] }), false);
  for (const status of ["submitted", "approved", "locked"]) {
    const result = { status, components: [part] };
    assert.deepEqual(editableResultComponents([manual, hybrid], result), []);
    assert.equal(hasUnsavedResultScores("student", [manual, hybrid], drafts, result), false);
    assert.deepEqual(buildManualScores("student", [manual, hybrid], drafts, result), []);
  }
});

test("teacher saves only dirty fields, retaining an explicit clear", () => {
  const other = { id: "ca2", name: "CA2", maximum_score: 50, is_examinable: false };
  const result = { status: "draft", components: [
    { assessment_component_id: "ca1", score: 10 },
    { assessment_component_id: "ca2", score: 15 },
  ] };
  assert.deepEqual(buildManualScores("student", [manual, other], { "student:ca1": "10" }, result), []);
  assert.deepEqual(buildManualScores("student", [manual, other], { "student:ca1": "" }, result), [
    { assessment_component_id: "ca1", score: null },
  ]);
});
