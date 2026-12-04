// Keep the field's raw text in form state; parse only the number used for an action.
export function parseWholeNumberInput(raw, { min = 0, max = Number.MAX_SAFE_INTEGER } = {}) {
  if (typeof raw !== "string" || raw.trim() === "") return null;
  const value = Number(raw);
  return Number.isSafeInteger(value) && value >= min && value <= max ? value : null;
}
