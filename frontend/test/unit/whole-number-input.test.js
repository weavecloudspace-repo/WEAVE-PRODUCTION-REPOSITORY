import assert from "node:assert/strict";
import test from "node:test";
import { parseWholeNumberInput } from "../../src/utils/wholeNumberInput.js";

test("an empty or non-whole draft is not a valid positive amount", () => {
  for (const raw of ["", " ", "-", "1.5", "abc", "0", "-1", "9007199254740992"]) {
    assert.equal(parseWholeNumberInput(raw, { min: 1 }), null, raw);
  }
  assert.equal(parseWholeNumberInput("0"), 0);
});

test("question count retains the existing 1–50 request limits", () => {
  const bounds = { min: 1, max: 50 };
  assert.equal(parseWholeNumberInput("1", bounds), 1);
  assert.equal(parseWholeNumberInput("25", bounds), 25);
  assert.equal(parseWholeNumberInput("50", bounds), 50);
  assert.equal(parseWholeNumberInput("51", bounds), null);
});

test("a credit amount leaves the field as text but becomes a number for requests", () => {
  assert.equal(parseWholeNumberInput("125", { min: 1 }), 125);
});
