import { emptyResultJobMessage, isEmptyResultJob, isTeacherCommentJob, jobLabel, reportGenerationCounts } from "./jobDisplay.js";

const terminal = new Set(["completed", "failed", "partially_completed", "cancelled"]);
export const isJobOutcome = (job) => Boolean(job?.id) && terminal.has(job.status);

const endedAt = (job) => Date.parse(job.finished_at || job.completed_at || job.updated_at || "");

export function latestJobOutcome(previous, incoming) {
  if (!isJobOutcome(incoming)) return previous;
  if (previous) {
    const current = previous.job;
    const oldTime = endedAt(current);
    const newTime = endedAt(incoming);
    if (Number.isFinite(oldTime) && Number.isFinite(newTime) && newTime < oldTime) return previous;
    if (current.kind === incoming.kind && current.id === incoming.id && current.status === incoming.status
      && (oldTime === newTime || (!Number.isFinite(oldTime) && !Number.isFinite(newTime)))) return previous;
  }
  return { job: incoming, dismissed: false };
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

const count = (value) => Math.max(0, Number(value) || 0);

export function completionCopy(job) {
  const scope = job.class_name || job.class_label;
  if (["failed", "cancelled"].includes(job.status)) {
    const detail = [scope, "Open the job for details."].filter(Boolean).join(" · ");
    return {
      title: job.status === "cancelled" ? `Cancelled: ${jobLabel(job)}` : `Couldn’t finish: ${jobLabel(job)}`,
      detail,
      tone: "warning",
    };
  }
  if (isEmptyResultJob(job)) {
    return {
      title: "No eligible results",
      detail: [scope, emptyResultJobMessage(job)].filter(Boolean).join(" · "),
      tone: "warning",
    };
  }
  if (isTeacherCommentJob(job)) {
    const submitting = job.kind === "teacher_comment.submit";
    const processed = count(job.processed);
    const skipped = count(job.skipped);
    return {
      title: submitting
        ? (processed ? "Comment submission finished" : "No comment drafts submitted")
        : (processed ? "Comment drafting finished" : "No comment drafts created"),
      detail: [scope, `${processed} ${submitting ? "submitted" : "drafted"} · ${skipped} skipped`].filter(Boolean).join(" · "),
      tone: !processed || skipped ? "warning" : "success",
    };
  }
  if (job.kind === "import") {
    const imported = count(job.successful_rows);
    const summary = `${imported} ${imported === 1 ? "row" : "rows"} imported`;
    const partial = job.status === "partially_completed" || count(job.failed_rows) > 0;
    return partial
      ? { title: "Bulk import completed with skips", detail: `${summary} · ${count(job.failed_rows)} need attention`, tone: "warning" }
      : { title: "Bulk import completed", detail: `${summary}.`, tone: "success" };
  }
  const action = job.kind === "result.transition" ? transitions[job.target_status] : results[job.kind];
  const skipped = count(job.skipped);
  const summary = reportGenerationCounts(job) ?? `${count(job.processed)} succeeded · ${skipped} skipped`;
  return {
    title: skipped ? `${action || "Job completed"} with skips` : (action || "Academic job completed"),
    detail: [scope, summary].filter(Boolean).join(" · "),
    tone: skipped ? "warning" : "success",
  };
}
