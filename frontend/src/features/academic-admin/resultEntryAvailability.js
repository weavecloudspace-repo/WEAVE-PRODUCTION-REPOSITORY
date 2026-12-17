const sameSubjectScope = (result, assignment) => {
  if (result?.curriculum_subject_id && assignment?.curriculum_subject_id) {
    return result.curriculum_subject_id === assignment.curriculum_subject_id;
  }
  return Boolean(result?.subject_id && result.subject_id === assignment?.subject_id);
};

export const resultForAssignment = (results, assignment) =>
  (results || []).find((result) => sameSubjectScope(result, assignment)) || null;

export const resultHasAllComponentScores = (result) => {
  const components = Array.isArray(result?.components) ? result.components : [];
  // Hybrid scores can be non-null while a CBT or theory lane remains incomplete.
  return components.length > 0 && components.every((component) => component.is_complete === true);
};

export const assignmentsAvailableForEntry = (assignments, results, classId) =>
  (assignments || []).filter(
    (assignment) =>
      (!classId || assignment.class_id === classId) &&
      !resultHasAllComponentScores(resultForAssignment(results, assignment)),
  );

export const componentScoresForAssignment = (results, assignment) => {
  const result = resultForAssignment(results, assignment);
  return Object.fromEntries(
    (result?.components || []).map((component) => [
      component.assessment_component_id,
      component.score ?? "",
    ]),
  );
};

export const loadClassTeacherAssignments = async (fetchPage, classId) => {
  if (!classId) return [];
  const limit = 100;
  let skip = 0;
  const assignments = [];
  while (true) {
    const response = await fetchPage({
      class_id: classId,
      status: "current",
      skip,
      limit,
    });
    const page = Array.isArray(response?.items) ? response.items : [];
    assignments.push(...page);
    const total = Number(response?.total ?? assignments.length);
    if (!page.length || assignments.length >= total) return assignments;
    skip += page.length;
  }
};

// A result belongs to the curriculum scope, not to a particular teacher.
export const currentAssignmentForResultEdit = (assignments, result, filters) => {
  if (
    !result?.id || !result.tenant_id || !result.curriculum_subject_id ||
    result.class_id !== filters.class_id ||
    result.academic_session_id !== filters.academic_session_id ||
    result.academic_term_id !== filters.academic_term_id
  ) return null;

  const matches = assignments.filter((assignment) =>
    assignment.id &&
    assignment.status === "current" &&
    assignment.tenant_id === result.tenant_id &&
    assignment.class_id === result.class_id &&
    assignment.curriculum_subject_id === result.curriculum_subject_id
  );
  return matches.length === 1 ? matches[0] : null;
};

export const buildResultSubjectOptions = (classSubjects, recordedSubjects) => {
  const byId = new Map();
  for (const subject of [...(classSubjects || []), ...(recordedSubjects || [])]) {
    const id = subject?.subject_id || subject?.id;
    if (!id) continue;
    const name = subject.subject_name || subject.name;
    const code = subject.subject_code || subject.code;
    byId.set(id, {
      value: id,
      label: [name, code].filter(Boolean).join(" · ") || "Subject",
    });
  }
  return [...byId.values()].sort((a, b) => a.label.localeCompare(b.label));
};

const scoreValue = (value) =>
  value === "" || value == null ? null : Number(value);

export const buildAdminComponentScores = (components, form) =>
  components.flatMap((component) => {
    if (form.tma_managed.has(component.id)) return [];
    const score = scoreValue(form.component_scores?.[component.id]);
    if (!component.is_hybrid) {
      return [{ assessment_component_id: component.id, score }];
    }
    const part = form.hybrid_parts?.[component.id];
    if (part?.cbt_score == null) return [];
    const corrected = form.cbt_changes?.[component.id];
    return [{
      assessment_component_id: component.id,
      theory_score: score,
      ...(corrected !== undefined && Number(corrected) !== Number(part.cbt_score)
        ? { cbt_score: Number(corrected), correction_reason: form.correction_reasons?.[component.id]?.trim() }
        : {}),
    }];
  });
