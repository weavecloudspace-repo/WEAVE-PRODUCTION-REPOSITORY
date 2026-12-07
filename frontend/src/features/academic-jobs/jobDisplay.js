const jobLabels = {
  "result.reopen": "Reopen locked results",
  "report.generate": "Generate report cards",
  "report.publish": "Publish report cards",
  "report.archive": "Archive report cards",
  "report.reopen": "Reopen report cards",
  "import": "Bulk import",
  "teacher_comment.draft": "Draft class comments",
  "teacher_comment.submit": "Submit class comment drafts",
};
const transitionLabels = {
  submitted: "Submit results",
  approved: "Approve results",
  locked: "Lock results",
};

export const isTeacherCommentJob = (job) =>
  job?.kind === "teacher_comment.draft" || job?.kind === "teacher_comment.submit";

export const isActiveJob = ({ status }) => status === "queued" || status === "running";
export const canCancelAcademicJob = (job) => Boolean(
  job?.id && job.kind !== "import" && job.can_cancel === true && job.status === "queued",
);
export const jobLabel = (job) =>
  job.kind === "result.transition"
    ? transitionLabels[job.target_status] || "Update result status"
    : jobLabels[job.kind] || "Academic job";

export const isEmptyResultJob = (job) =>
  job?.kind === "result.transition" && job.status === "completed" && job.total === 0;

export function emptyResultJobMessage(job) {
  return {
    submitted: "No draft results were available to submit.",
    approved: "No submitted results were available to approve.",
    locked: "No approved results were available to lock.",
  }[job.target_status] || "No eligible results when this job started.";
}

export function jobStatusLabel(job) {
  if (job.kind === "teacher_comment.draft" && job.status === "completed" && !job.processed) return "No drafts created";
  if (job.kind === "teacher_comment.submit" && job.status === "completed" && !job.processed) return "No drafts submitted";
  if (isEmptyResultJob(job)) return "No eligible results";
  if (job.status === "completed") return job.skipped ? "Completed with skips" : "Completed";
  return { queued: "Queued", running: "Running", failed: "Failed", cancelled: "Cancelled" }[job.status] || "Unknown";
}

export function jobPath(job) {
  const id = encodeURIComponent(job.id);
  if (isTeacherCommentJob(job)) return `/teacher/student-comments/jobs?job=${id}&details=1`;
  if (job.kind === "import") return `/admin/imports/history?job=${id}`;
  const workspace = job.kind.startsWith("report.") ? "report-cards" : "results";
  return `/admin/academic/${workspace}/jobs?job=${id}`;
}

export function importJobForDisplay(record) {
  if (!record?.id || !["pending", "processing"].includes(record.status)) return null;
  if (record.status === "pending" && record.metadata_json?.dry_run && !record.metadata_json?.confirmed_at) {
    return null;
  }
  return {
    id: record.id,
    kind: "import",
    status: record.status === "processing" && record.background_started !== false ? "running" : "queued",
    total: record.total_rows ?? null,
    processed: record.processed_rows ?? 0,
    skipped: 0,
    class_name: record.original_filename || "Import History",
    updated_at: record.updated_at || record.created_at,
  };
}

export function reportGenerationCounts(job) {
  if (job.kind !== "report.generate" || job.refreshed == null || job.status === "cancelled") return null;
  const processed = Math.max(0, Number(job.processed) || 0);
  const refreshed = Math.min(processed, Math.max(0, Number(job.refreshed) || 0));
  const skipped = Math.max(0, Number(job.skipped) || 0);
  return `${processed - refreshed} created · ${refreshed} refreshed · ${skipped} skipped`;
}

export function jobProgress(job) {
  const total = job.total == null ? null : Number(job.total);
  const done = Math.max(0, (Number(job.processed) || 0) + (Number(job.skipped) || 0));
  if (!Number.isFinite(total) || total <= 0) return { total: null, done, percent: null };
  const clamped = Math.min(total, done);
  return { total, done: clamped, percent: (clamped / total) * 100 };
}
