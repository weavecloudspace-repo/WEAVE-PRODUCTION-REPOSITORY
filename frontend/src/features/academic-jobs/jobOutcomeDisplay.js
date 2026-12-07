const outcomeActions = {
  "result.reopen": "Result reopened",
  "teacher_comment.draft": "Comment saved as a draft",
  "teacher_comment.submit": "Comment submitted",
  "report.generate": "Report card generated",
  "report.publish": "Report card published",
  "report.archive": "Report card archived",
  "report.reopen": "Report card reopened",
};

const resultActions = {
  submitted: "Result submitted",
  approved: "Result approved",
  locked: "Result locked",
};

export function jobOutcomeCopy(job, outcome) {
  const student = outcome.student_name || (outcome.admission_number ? "Student name unavailable" : "Student record unavailable");
  const context = [outcome.subject_name, outcome.admission_number && `Admission no. ${outcome.admission_number}`].filter(Boolean).join(" · ");
  const action = job.kind === "result.transition" ? resultActions[job.target_status] : outcomeActions[job.kind];
  const issue = outcome.reason === "Every configured assessment component must be complete."
    ? "Some required assessment marks are missing or incomplete. Complete them in Results, then submit again."
    : outcome.reason?.replace(/\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b/gi, "the referenced record");
  return {
    student,
    context,
    message: outcome.status === "processed" ? (action || "Record processed") : (issue || "Weave skipped this record. Review it before trying again."),
  };
}
