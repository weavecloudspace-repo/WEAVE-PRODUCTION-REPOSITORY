export function clampScore(value) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return 0;
  return Math.min(100, Math.max(0, numeric));
}

const THUMB_HIT_RADIUS = 16;
const DIRECTION_THRESHOLD = 2;

export function startRangeDrag(x, width, minimum, maximum) {
  if (width <= 0) return null;

  const minDistance = Math.abs(x - (minimum / 100) * width);
  const maxDistance = Math.abs(x - (maximum / 100) * width);
  const grabbedThumb = Math.min(minDistance, maxDistance) <= THUMB_HIT_RADIUS;
  let handle = minDistance <= maxDistance ? "minimum" : "maximum";
  if (minimum === maximum && grabbedThumb) {
    // At the boundaries only one handle can move away from the other.
    handle = minimum === 0 ? "maximum" : maximum === 100 ? "minimum" : null;
  }

  return {
    handle,
    x,
    width,
    minimum,
    maximum,
    grabbedThumb,
  };
}

export function resolveRangeDrag(drag, x) {
  const dx = x - drag.x;
  const handle = drag.handle ?? (
    Math.abs(dx) < DIRECTION_THRESHOLD ? null : dx < 0 ? "minimum" : "maximum"
  );
  if (!handle) return null;

  const percentage = drag.grabbedThumb
    ? drag[handle] + (dx / drag.width) * 100
    : (x / drag.width) * 100;
  return { handle, value: clampScore(Math.round(percentage)) };
}

export function updateRangeBound(handle, value, minimum, maximum) {
  const next = clampScore(value);
  return handle === "minimum"
    ? { minimum: Math.min(next, maximum), maximum }
    : { minimum, maximum: Math.max(next, minimum) };
}

// A partial or invalid edit is not a new committed percentage.
export function parseRangeEntry(raw) {
  if (raw.trim() === "") return null;
  const value = Number(raw);
  return Number.isInteger(value) && value >= 0 && value <= 100 ? value : null;
}

export function rangeFromNumberEntry(handle, raw, original) {
  const value = parseRangeEntry(raw);
  if (value === null) return original;
  if (handle === "minimum") {
    return { minimum: value, maximum: Math.max(original.maximum, value) };
  }
  return { minimum: Math.min(original.minimum, value), maximum: value };
}
