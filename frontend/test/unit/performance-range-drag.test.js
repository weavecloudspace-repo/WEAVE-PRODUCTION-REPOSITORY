import assert from "node:assert/strict";
import test from "node:test";
import {
  parseRangeEntry,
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

test("manual range entry can be cleared and retyped without committing an invalid prefix", () => {
  assert.equal(parseRangeEntry("", 60, 100), null);
  assert.equal(parseRangeEntry("9", 60, 100), null);
  assert.equal(parseRangeEntry("95", 60, 100), 95);
  assert.equal(parseRangeEntry("9.5", 0, 100), null);
  assert.equal(parseRangeEntry("101", 60, 100), null);
});

test("manual range entry accepts equal bounds and both inclusive endpoints", () => {
  assert.equal(parseRangeEntry("0", 0, 60), 0);
  assert.equal(parseRangeEntry("60", 0, 60), 60);
  assert.equal(parseRangeEntry("60", 60, 100), 60);
  assert.equal(parseRangeEntry("100", 60, 100), 100);
});
