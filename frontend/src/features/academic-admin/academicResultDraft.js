import { hybridCbtState } from "../../utils/hybridCbtState.js";
import { tmaManagedComponentIds } from "../../utils/tmaManagedScores.js";

const score = (value) => value == null || value === "" ? null : Number(value);
const mapParts = (result) => Object.fromEntries((result?.components || []).map((part) => [part.assessment_component_id, part]));
const entered = (part) => score(part?.is_hybrid ? part.theory_score : part?.score);

export function reconcileAdminResultDraft(form, latest) {
  const prior = form.serverResult;
  const previous = mapParts(prior);
  const next = mapParts(latest);
  const managed = tmaManagedComponentIds(latest);
  const component_scores = {};
  const conflicts = new Set(form.conflicts || []);
  const locked = Boolean(latest && latest.status !== "draft");
  const serverAppeared = Boolean(form.serverAppeared || (!prior && latest));
  for (const id of new Set([...Object.keys(form.component_scores), ...Object.keys(next)])) {
    const oldValue = entered(previous[id]);
    const newValue = entered(next[id]);
    const typed = score(form.component_scores[id]);
    const dirty = typed !== oldValue;
    const editingCbt = form.cbt_changes[id] !== undefined && score(form.cbt_changes[id]) !== score(previous[id]?.cbt_score);
    const previousMode = hybridCbtState(previous[id]);
    const latestMode = hybridCbtState(next[id]);
    const becameUnavailable = locked || managed.has(id) || (prior && !latest);
    const changedManual = oldValue !== newValue || previousMode !== latestMode ||
      previous[id]?.theory_maximum_score !== next[id]?.theory_maximum_score;
    const changedCbt = score(previous[id]?.cbt_score) !== score(next[id]?.cbt_score) ||
      previous[id]?.cbt_maximum_score !== next[id]?.cbt_maximum_score;
    if (((dirty || editingCbt) && becameUnavailable) || (dirty && changedManual) || (editingCbt && changedCbt)) {
      conflicts.add(id);
    }
    component_scores[id] = dirty ? form.component_scores[id] : (newValue ?? "");
  }
  const cbt_changes = { ...form.cbt_changes };
  for (const id of Object.keys(cbt_changes)) {
    if (!conflicts.has(id) && score(cbt_changes[id]) === score(previous[id]?.cbt_score)) delete cbt_changes[id];
  }
  return {
    ...form,
    component_scores,
    cbt_changes,
    hybrid_parts: Object.fromEntries(Object.entries(next).filter(([, part]) => part.is_hybrid && part.cbt_score != null)),
    tma_managed: managed,
    conflictBlocked: locked || Boolean(prior && !latest) || serverAppeared,
    serverAppeared,
    conflicts: [...conflicts],
    serverResult: latest,
  };
}
