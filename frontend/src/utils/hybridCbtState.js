// A missing theory maximum means the allocation is unknown, not zero theory marks.
export function hybridCbtState(part) {
  if (part?.cbt_score == null || part.cbt_maximum_score == null) return "pending";
  const maximum = part.theory_maximum_score;
  if ((typeof maximum !== "number" && typeof maximum !== "string") ||
      (typeof maximum === "string" && maximum.trim() === "")) return "pending";
  const theoryMaximum = Number(maximum);
  if (!Number.isFinite(theoryMaximum) || theoryMaximum < 0) return "pending";
  return theoryMaximum === 0 ? "full" : "split";
}
