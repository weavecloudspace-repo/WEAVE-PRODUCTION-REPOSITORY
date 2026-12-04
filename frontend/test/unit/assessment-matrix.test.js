import assert from "node:assert/strict";
import test from "node:test";
import {
  assessmentColumnGroups,
  buildAssessmentMatrix,
  formatAssessmentCell,
} from "../../src/utils/assessmentMatrix.js";

const component = (code, { score = 1, maximum_score = 20, ...more } = {}) =>
  ({ code, name: code.toUpperCase(), score, maximum_score, ...more });

test("aligns by component rather than array order, preserving zero and missing scores", () => {
  const lines = [
    { name: "Math", components: [component("exam", { position: 3, score: "40.00", maximum_score: 60 }),
      component("ca1", { position: 1, score: 0 })] },
    { name: "Art", components: [component("ca1", { position: 1, score: "0.00", maximum_score: 10 }),
      component("test", { position: 2, score: 11 })] },
  ];
  const { columns, rows } = buildAssessmentMatrix(lines);
  assert.deepEqual(columns.map(({ label }) => label), ["CA1", "TEST", "EXAM"]);
  assert.deepEqual(rows.map(({ cells }) => cells.map(formatAssessmentCell)), [
    ["0/20", "—", "40.00/60"], ["0.00/10", "11/20", "—"],
  ]);
});

test("an older item with no code is aligned with the known ID; duplicate cells are retained", () => {
  const matrix = buildAssessmentMatrix([
    { components: [{ name: "Oral", assessment_component_id: "oral", score: 0 }] },
    { components: [component("oral", { assessment_component_id: "oral", score: 2 }),
      component("oral", { assessment_component_id: "oral-2", score: 3 })] },
  ]);
  assert.equal(matrix.columns.length, 2);
  assert.deepEqual(matrix.rows.map(({ cells }) => cells.map(formatAssessmentCell)), [
    ["0", "—"], ["2/20", "3/20"],
  ]);
});

test("splits wide printouts without dropping components or changing student rows", () => {
  const lines = [{ id: "row-1", components: Array.from({ length: 13 }, (_, i) => component(`c${i}`)) }];
  const matrix = buildAssessmentMatrix(lines);
  const groups = assessmentColumnGroups(matrix);
  assert.deepEqual(groups.map(({ columns }) => columns.length), [5, 5, 3]);
  assert.deepEqual(groups.flatMap(({ columns }) => columns), matrix.columns);
  assert.deepEqual(groups.flatMap(({ rows }) => rows[0].cells), matrix.rows[0].cells);
  assert.ok(groups.every(({ rows }) => rows[0].line === lines[0]));
});
