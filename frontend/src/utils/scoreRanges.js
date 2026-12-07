function scoreNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function scoreMatchesRange(score, minimum, maximum, activeMinima) {
  if (score === null || minimum === null || maximum === null) return false;
  if (minimum <= score && score <= maximum) return true;
  const cutoff = maximum + 1;
  return Number.isInteger(minimum) && Number.isInteger(maximum) &&
    maximum < score && score < cutoff && activeMinima.has(cutoff) &&
    !Array.from(activeMinima).some((start) => maximum < start && start < cutoff);
}

export function activeCommentTemplatesForScore(templates, performance) {
  const score = scoreNumber(performance);
  if (score === null) return [];
  const active = templates.filter((template) => template.status === "active");
  const minima = new Set(active.map((item) => scoreNumber(item.minimum_score)).filter((value) => value !== null));
  return active.filter((item) => scoreMatchesRange(
    score, scoreNumber(item.minimum_score), scoreNumber(item.maximum_score), minima,
  ));
}
