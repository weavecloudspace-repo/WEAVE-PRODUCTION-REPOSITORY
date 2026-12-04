import assert from "node:assert/strict";
import test from "node:test";
import {
  parseRangeEntry,
  rangeFromNumberEntry,
  resolveRangeDrag,
  startRangeDrag,
  updateRangeBound,
} from "../../src/components/reporting/performanceRangeDrag.js";

test("each handle is selected independently without jumping on an off-center grab", () => {
  const minimum = startRangeDrag(86, 400, 20, 80);
  const maximum = startRangeDrag(310, 400, 20, 80);
  assert.deepEqual(resolveRangeDrag(minimum, 86), { handle: "minimum", value: 20 });
  assert.deepEqual(resolveRangeDrag(minimum, 126), { handle: "minimum", value: 30 });
  assert.deepEqual(resolveRangeDrag(maximum, 310), { handle: "maximum", value: 80 });
  assert.deepEqual(resolveRangeDrag(maximum, 270), { handle: "maximum", value: 70 });
});

test("equal handles split by initial movement, with a small dead zone for taps", () => {
  const drag = startRangeDrag(202, 400, 50, 50);
  assert.equal(resolveRangeDrag(drag, 201), null);
  assert.deepEqual(resolveRangeDrag(drag, 162), { handle: "minimum", value: 40 });
  assert.deepEqual(resolveRangeDrag(drag, 242), { handle: "maximum", value: 60 });
  const locked = { ...drag, handle: "minimum" };
  const move = resolveRangeDrag(locked, 242);
  assert.equal(move.handle, "minimum");
  assert.deepEqual(updateRangeBound(move.handle, move.value, 40, 50), { minimum: 50, maximum: 50 });
});

test("close but distinct thumbs choose the one nearest the pointer", () => {
  assert.equal(startRangeDrag(197, 400, 49, 51).handle, "minimum");
  assert.equal(startRangeDrag(203, 400, 49, 51).handle, "maximum");
});

test("equal handles at the endpoints remain draggable and out-of-track movement is clamped", () => {
  assert.deepEqual(resolveRangeDrag(startRangeDrag(0, 400, 0, 0), 40), { handle: "maximum", value: 10 });
  assert.deepEqual(resolveRangeDrag(startRangeDrag(400, 400, 100, 100), 360), { handle: "minimum", value: 90 });
  assert.deepEqual(resolveRangeDrag(startRangeDrag(80, 400, 20, 80), -50), { handle: "minimum", value: 0 });
  assert.deepEqual(resolveRangeDrag(startRangeDrag(320, 400, 20, 80), 450), { handle: "maximum", value: 100 });
});

test("track clicks move the nearest handle and collapsed geometry is ignored", () => {
  const click = startRangeDrag(120, 400, 20, 80);
  assert.equal(click.grabbedThumb, false);
  assert.deepEqual(resolveRangeDrag(click, 120), { handle: "minimum", value: 30 });
  assert.equal(startRangeDrag(0, 0, 20, 80), null);
});

test("keyboard, numerical and pointer commits share the same inclusive bound logic", () => {
  assert.deepEqual(updateRangeBound("minimum", "105", 20, 80), { minimum: 80, maximum: 80 });
  assert.deepEqual(updateRangeBound("maximum", "-1", 20, 80), { minimum: 20, maximum: 20 });
  assert.deepEqual(updateRangeBound("minimum", "0", 20, 80), { minimum: 0, maximum: 80 });
  assert.deepEqual(updateRangeBound("maximum", "100", 20, 80), { minimum: 20, maximum: 100 });
});

test("manual whole-percent entry rejects incomplete or out-of-bounds input", () => {
  for (const raw of ["", " ", "abc", "-1", "9.5", "101"]) {
    assert.equal(parseRangeEntry(raw), null);
  }
  for (const raw of ["0", "54", "100"]) {
    assert.equal(parseRangeEntry(raw), Number(raw));
  }
});

test("crossing the other thumb moves both to the edited value", () => {
  const original = { minimum: 60, maximum: 70 };
  assert.deepEqual(rangeFromNumberEntry("minimum", "8", original), { minimum: 8, maximum: 70 });
  assert.deepEqual(rangeFromNumberEntry("minimum", "80", original), { minimum: 80, maximum: 80 });
  assert.deepEqual(rangeFromNumberEntry("maximum", "40", original), { minimum: 40, maximum: 40 });
});

test("a typed prefix does not change the opposite thumb of the finished range", () => {
  const original = { minimum: 80, maximum: 80 };
  assert.deepEqual(rangeFromNumberEntry("maximum", "9", original), { minimum: 9, maximum: 9 });
  assert.deepEqual(rangeFromNumberEntry("maximum", "95", original), { minimum: 80, maximum: 95 });
  assert.equal(rangeFromNumberEntry("maximum", "", original), original);
  assert.equal(rangeFromNumberEntry("maximum", "101", original), original);
});
