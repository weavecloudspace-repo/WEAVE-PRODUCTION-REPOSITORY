import assert from "node:assert/strict";
import test from "node:test";
import { activeCommentTemplatesForScore } from "../../src/utils/scoreRanges.js";

const band = (id, minimum_score, maximum_score, status = "active") => (
  { id, minimum_score, maximum_score, status }
);
const lower = band("lower", "40", "49");
const upper = band("upper", "50", "59");

test("adjacent whole-number bands bridge the fraction without rounding the score", () => {
  const options = [lower, upper];
  assert.deepEqual(activeCommentTemplatesForScore(options, "49.81"), [lower]);
  assert.deepEqual(activeCommentTemplatesForScore(options, "50.00"), [upper]);
});

test("inactive neighbors, intentional gaps and explicit fractional bands are not bridged", () => {
  const fractional = band("fractional", "49.25", "49.75");
  assert.deepEqual(activeCommentTemplatesForScore([lower, { ...upper, status: "archived" }], 49.81), []);
  assert.deepEqual(activeCommentTemplatesForScore([band("gap", 40, 48), upper], 48.81), []);
  assert.deepEqual(activeCommentTemplatesForScore([lower, fractional, upper], 49.81), []);
  assert.deepEqual(activeCommentTemplatesForScore([lower, fractional, upper], 49.50), [fractional]);
});

test("zero is valid and a missing performance must not be treated as zero", () => {
  const low = band("low", 0, 39);
  assert.deepEqual(activeCommentTemplatesForScore([low, lower], 0), [low]);
  assert.deepEqual(activeCommentTemplatesForScore([low, lower], null), []);
});
