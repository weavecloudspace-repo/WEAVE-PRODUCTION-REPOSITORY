import { tmaManagedComponentIds } from "../../utils/tmaManagedScores.js";
import { hybridCbtState } from "../../utils/hybridCbtState.js";

export async function loadAllItems(fetchPage, signal) {
  const items = [];
  const limit = 100;
  while (!signal?.aborted) {
    const response = await fetchPage({ skip: items.length, limit });
    if (signal?.aborted) return [];
    const page = response?.items || [];
    items.push(...page);
    if (!page.length || items.length >= (response?.total ?? items.length)) break;
  }
  return items;
}

export function currentAcademicContext(sessions, terms) {
  const session = sessions.find((item) => item.is_current) || null;
  const term = session
    ? terms.find((item) => item.is_current && item.academic_session_id === session.id) || null
    : null;
  return { session, term };
}

export function editableResultComponents(components, result = null) {
  if (result && result.status && result.status !== "draft") return [];
  const managed = tmaManagedComponentIds(result);
  return components.filter((component) => {
    if (managed.has(component.id)) return false;
    if (component.is_examinable === false) return true;
    if (!component.is_hybrid) return false;
    const part = (result?.components || []).find((item) => item.assessment_component_id === component.id);
    return hybridCbtState(part) === "split";
  });
}

function normalizedScore(value) {
  return value === "" || value == null ? null : Number(value);
}

export function hasUnsavedResultScores(studentId, components, drafts, result = null) {
  return editableResultComponents(components, result).some((component) => {
    const part = (result?.components || []).find((item) => item.assessment_component_id === component.id);
    const stored = component.is_hybrid ? part?.theory_score : part?.score;
    const raw = drafts[`${studentId}:${component.id}`] ?? stored;
    return normalizedScore(raw) !== normalizedScore(stored);
  });
}

export function buildManualScores(studentId, components, drafts, result = null) {
  return editableResultComponents(components, result).flatMap((component) => {
    const part = (result?.components || []).find((item) => item.assessment_component_id === component.id);
    const key = `${studentId}:${component.id}`;
    if (!Object.hasOwn(drafts, key)) return [];
    const score = normalizedScore(drafts[key]);
    const stored = normalizedScore(component.is_hybrid ? part?.theory_score : part?.score);
    if (part && score === stored) return [];
    const maximum = component.is_hybrid ? Number(part.theory_maximum_score) : Number(component.maximum_score);
    if (score !== null && (!Number.isFinite(score) || score < 0 || score > maximum)) {
      throw new Error(`${component.name} must be between 0 and ${component.is_hybrid ? maximum : component.maximum_score}.`);
    }
    return component.is_hybrid
      ? [{ assessment_component_id: component.id, theory_score: score }]
      : [{ assessment_component_id: component.id, score }];
  });
}

export function resultReadiness(components, result) {
  const scores = new Map((result?.components || []).map((item) => [item.assessment_component_id, item.score]));
  const manual = components.filter((component) => component.is_examinable === false);
  const exam = components.filter((component) => component.is_examinable !== false);
  const hasScore = (component) => {
    if (component.is_hybrid) return (result?.components || []).find((item) => item.assessment_component_id === component.id)?.is_complete === true;
    return scores.get(component.id) != null;
  };
  const manualEntered = manual.filter(hasScore).length;
  const examEntered = exam.filter(hasScore).length;
  return {
    manualEntered,
    manualRequired: manual.length,
    examEntered,
    examRequired: exam.length,
    ready: components.length > 0 && manualEntered === manual.length && examEntered === exam.length,
  };
}

export function scoreFieldState(component, result) {
  const part = result?.components?.find((item) => item.assessment_component_id === component.id);
  const editable = editableResultComponents([component], result).length > 0;
  return {
    score: normalizedScore(component.is_hybrid ? part?.theory_score : part?.score),
    editable,
    maximum: Number(component.is_hybrid && part ? part.theory_maximum_score : component.maximum_score),
  };
}

export function scoreDraftConflict(base, component, result) {
  if (!base) return false;
  const latest = scoreFieldState(component, result);
  return !latest.editable || base.score !== latest.score || base.maximum !== latest.maximum;
}
