// Formatting only: leave the stored score and average unchanged.
const numeric = (value) =>
  (typeof value === "number" || typeof value === "string") &&
  String(value).trim() !== "" && Number.isFinite(Number(value));

export function formatScoreWithMaximum(score, maximum, fallback = "—") {
  if (!numeric(score)) return fallback;
  return numeric(maximum) && Number(maximum) > 0
    ? `${score} / ${maximum}`
    : String(score);
}

export function formatNormalizedScore(score, fallback = "—") {
  return formatScoreWithMaximum(score, 100, fallback);
}

// Report components carry the maxima snapshotted at issuance. An incomplete
// legacy snapshot has an unknown denominator; never infer it from the average.
export function reportLineMaximum(line) {
  const components = line?.components;
  if (!Array.isArray(components) || !components.length) return null;
  return sumPositiveMaximums(components.map((item) => item?.maximum_score));
}

function sumPositiveMaximums(values) {
  if (!values.length || values.some((value) => !numeric(value) || Number(value) <= 0)) return null;
  return Number(values.reduce((sum, value) => sum + Number(value), 0).toFixed(2));
}

export function reportCardMaximum(card) {
  return sumPositiveMaximums((Array.isArray(card?.lines) ? card.lines : []).map(reportLineMaximum));
}

export function averageResultMaximum(results) {
  // Match averageScore's cohort, including its legacy score coercion.
  const counted = (Array.isArray(results) ? results : []).filter((item) =>
    Number.isFinite(Number(item?.total_score)),
  );
  const maximum = sumPositiveMaximums(counted.map((item) => item?.maximum_score));
  return maximum == null ? null : Number((maximum / counted.length).toFixed(2));
}
