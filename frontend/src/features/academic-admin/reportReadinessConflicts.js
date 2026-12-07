function missingSubjects(row) {
  return Array.isArray(row.missing_subject_names)
    ? row.missing_subject_names.filter((subject) => typeof subject === "string" && subject.trim())
    : [];
}

export function reportReadinessConflicts(row) {
  if (!row || row.report_readiness === "ready") return null;
  const status = row.teacher_comment_status;
  const needsResults = row.report_readiness === "waiting_for_results" || row.results_readiness === "incomplete";
  const subjects = missingSubjects(row);

  return {
    results: needsResults ? {
      subjects,
      locked: row.submitted_count,
      expected: row.expected_count,
    } : null,
    teacherComment: status === "missing" || status === "needs_review"
      ? status
      : row.report_readiness === "override_required" ? "required" : null,
  };
}

export function teacherReadinessConflicts(row) {
  if (row?.academic_ready !== false || !Number.isInteger(row.expected_count) ||
      !Number.isInteger(row.locked_count)) return null;
  const results = {
    locked: row.locked_count,
    expected: row.expected_count,
    subjects: missingSubjects(row),
  };
  return {
    results,
    teacherComment: null,
    performanceUnavailable: results.expected > 0 && results.locked >= results.expected && !results.subjects.length,
  };
}
