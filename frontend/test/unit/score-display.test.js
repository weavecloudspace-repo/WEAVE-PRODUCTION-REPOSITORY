import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  averageResultMaximum,
  formatNormalizedScore,
  formatScoreWithMaximum,
  reportCardMaximum,
  reportLineMaximum,
} from "../../src/utils/scoreDisplay.js";
import { reportCardIdentity } from "../../src/utils/reportCardIdentity.js";

test("score display labels the scale without rounding or treating missing marks as zero", () => {
  assert.equal(formatNormalizedScore("51.19"), "51.19 / 100");
  assert.equal(formatNormalizedScore("51.0"), "51.0 / 100");
  assert.equal(formatScoreWithMaximum(0, "70.00"), "0 / 70.00");
  assert.equal(formatScoreWithMaximum(null, 100), "—");
  assert.equal(formatScoreWithMaximum(" ", 100), "—");
  assert.equal(formatScoreWithMaximum(50, null), "50");
  assert.equal(formatScoreWithMaximum(50, 0), "50");
});

test("report totals sum only complete maximum snapshots and keep rank distinct", () => {
  const lineA = { components: [{ maximum_score: "10.25" }, { maximum_score: "89.75" }] };
  const lineB = { components: [{ maximum_score: "50.00" }] };
  assert.equal(reportLineMaximum(lineA), 100);
  assert.equal(reportCardMaximum({ lines: [lineA, lineB] }), 150);
  assert.equal(reportCardMaximum({ lines: [lineA, { components: [] }] }), null);
  const card = { lines: [lineA, lineB], average_score: "51.19", total_score: "76.79", position: 37, position_out_of: 79 };
  const [, [average, total, rank]] = reportCardIdentity(card);
  assert.equal(average.value, "51.19 / 100");
  assert.equal(total.value, "76.79 / 150");
  assert.equal(rank.value, "37/79");
});

test("raw dashboard average maximum uses the same results and not an assumed 100", () => {
  assert.equal(averageResultMaximum([{ total_score: 0, maximum_score: 50 }, { total_score: "51", maximum_score: "75" }]), 62.5);
  assert.equal(averageResultMaximum([{ total_score: 0, maximum_score: 50 }, { total_score: 51 }]), null);
  assert.equal(averageResultMaximum([]), null);
});

test("student assessment breakdown stacks assessments and total without replacing the teacher remark", () => {
  const page = readFileSync(new URL("../../src/pages/student/StudentSubjectDetailsPage.jsx", import.meta.url), "utf8");
  assert.match(page, /<dl aria-label=\{\x60Assessment scores for/);
  assert.match(page, /assessmentMatrix\.columns\.map/);
  assert.match(page, /<dt>Total<\/dt>/);
  assert.match(page, /Awaiting marks/);
  assert.match(page, /result\.remark, "No remark has been added yet\."/);
  assert.doesNotMatch(page, /<AssessmentResultTable/);
});
