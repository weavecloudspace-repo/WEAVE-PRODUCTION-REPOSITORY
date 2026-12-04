import assert from "node:assert/strict";
import test from "node:test";
import { hybridCbtState } from "../../src/utils/hybridCbtState.js";

test("unknown allocation never becomes full CBT", () => {
  for (const part of [
    undefined,
    { cbt_score: null, cbt_maximum_score: null, theory_maximum_score: null },
    { cbt_score: null, cbt_maximum_score: 60, theory_maximum_score: 0 },
    { cbt_score: 0, cbt_maximum_score: null, theory_maximum_score: 0 },
    { cbt_score: 0, cbt_maximum_score: 60, theory_maximum_score: null },
    { cbt_score: 0, cbt_maximum_score: 60, theory_maximum_score: "" },
  ]) assert.equal(hybridCbtState(part), "pending");
});

test("zero CBT score is synchronized for both full and split allocations", () => {
  assert.equal(hybridCbtState({ cbt_score: 0, cbt_maximum_score: 60, theory_maximum_score: "0.00" }), "full");
  assert.equal(hybridCbtState({ cbt_score: "0.00", cbt_maximum_score: 40, theory_maximum_score: "20.00" }), "split");
});
