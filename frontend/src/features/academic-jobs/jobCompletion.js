export const JOB_FEEDBACK_TOAST = { duration: 5000, jobFeedback: true };

// Treat the workspaces and their job histories as already in context.
export function isJobWorkspace(pathname, job) {
  const path = pathname.replace(/\/+$/, "");
  if (job.kind === "import") return path === "/admin/imports" || path.startsWith("/admin/imports/");
  const workspace = job.kind.startsWith("report.") ? "report-cards" : "results";
  const base = `/admin/academic/${workspace}`;
  return path === base || path === `${base}/jobs`;
}

export function completionCopy(job) {
  const count = (value) => Math.max(0, Number(value) || 0);
  if (job.kind === "import") {
    const imported = count(job.successful_rows);
    return { title: "Bulk import completed", detail: `${imported} ${imported === 1 ? "row" : "rows"} imported.` };
  }
  const results = {
    "result.reopen": "Results reopened",
    "report.generate": "Report card generation finished",
    "report.publish": "Report card publishing finished",
    "report.archive": "Report card archiving finished",
    "report.reopen": "Report card reopening finished",
  };
  const transitions = {
    submitted: "Result submission finished",
    approved: "Result approval finished",
    locked: "Result locking finished",
  };
  const title = job.kind === "result.transition" ? transitions[job.target_status] : results[job.kind];
  const summary = `${count(job.processed)} succeeded · ${count(job.skipped)} skipped`;
  const scope = job.class_name || job.class_label;
  return { title: title || "Academic job completed", detail: [scope, summary].filter(Boolean).join(" · ") };
}
