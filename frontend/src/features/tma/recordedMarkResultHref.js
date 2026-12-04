export function recordedMarkResultHref(mark, academicSessionId, academicTermId) {
  const params = new URLSearchParams({
    view: "overview",
    class_id: mark.class_id,
    academic_session_id: academicSessionId,
    academic_term_id: academicTermId,
    search: mark.admission_number || mark.student_name,
  });
  if (mark.subject_id) params.set("subject_id", mark.subject_id);
  return `/admin/academic/results?${params}`;
}
