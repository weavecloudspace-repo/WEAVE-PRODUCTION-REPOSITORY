import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  canCancelAcademicJob,
  importJobForDisplay,
  isActiveJob,
  jobLabel,
  jobPath,
  jobProgress,
  reportGenerationCounts,
  jobStatusLabel,
} from "../../src/features/academic-jobs/jobDisplay.js";

import { completionCopy, latestJobOutcome } from "../../src/features/academic-jobs/jobCompletion.js";

const source = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("jobs deep link to their exact feature page", () => {
  assert.equal(jobPath({ id: "a&b/c", kind: "result.transition" }), "/admin/academic/results/jobs?job=a%26b%2Fc");
  assert.equal(jobPath({ id: "123", kind: "report.generate" }), "/admin/academic/report-cards/jobs?job=123");
  assert.equal(jobPath({ id: "import-id", kind: "import" }), "/admin/imports/history?job=import-id");
  assert.equal(jobLabel({ kind: "result.transition", target_status: "locked" }), "Lock results");
});

test("the Jobs badge includes only queued or running work", () => {
  for (const status of ["queued", "running"]) assert.equal(isActiveJob({ status }), true);
  for (const status of ["completed", "failed", "cancelled"]) assert.equal(isActiveJob({ status }), false);
  assert.equal(jobStatusLabel({ status: "completed", skipped: 3 }), "Completed with skips");
});

test("real progress includes skipped records without inventing an unknown percentage", () => {
  assert.deepEqual(jobProgress({ total: 40, processed: 23, skipped: 1 }), { total: 40, done: 24, percent: 60 });
  assert.deepEqual(jobProgress({ total: null, processed: 4 }), { total: null, done: 4, percent: null });
  assert.deepEqual(jobProgress({ total: 10, processed: 12 }), { total: 10, done: 10, percent: 100 });
});

test("import drafts and terminal imports are not active; worker start separates queued from running", () => {
  assert.equal(importJobForDisplay({ id: "draft", status: "pending", metadata_json: { dry_run: true } }), null);
  assert.equal(importJobForDisplay({ id: "complete", status: "completed" }), null);
  assert.equal(importJobForDisplay({ id: "queued", status: "processing", background_started: false }).status, "queued");
  const active = importJobForDisplay({ id: "running", status: "processing", total_rows: 100, processed_rows: 60, failed_rows: 3 });
  assert.equal(active.status, "running");
  assert.equal(jobProgress(active).done, 60);
});

test("all bulk academic UI operations enqueue, but single generation keeps its existing route", () => {
  const bulk = source("features/academic-admin/BulkAcademicActionsWorkspace.jsx");
  for (const kind of ["result.reopen", "result.transition", "report.generate", "report.publish", "report.archive", "report.reopen"]) {
    assert.ok(bulk.includes(`academicJobsService.enqueue("${kind}"`), kind);
  }
  assert.doesNotMatch(bulk, /bulkAcademicService\./);
  const cards = source("features/academic-admin/ReportCardsWorkspace.jsx");
  assert.doesNotMatch(cards, /generationTarget|academicJobsService\.enqueue/u);
  assert.match(cards, /student_id: selectedStudent\.student_id/u);
  assert.match(cards, /reportCardService.generateReportCard\(payload\)/u);
});

test("active-only jobs listen for WebSocket events and reconnect without polling", () => {
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  assert.match(topbar, /active: true/);
  assert.match(topbar, /if \(!jobs.length && !completion && !checkingCount && !catchUp.length && !cancelTarget\) return null/);
  const updates = source("features/academic-jobs/useJobEvents.js");
  assert.match(updates, /academic_job.changed/);
  assert.match(updates, /bulk_import.changed/);
  assert.match(updates, /reconnected/);
  assert.doesNotMatch(updates, /setInterval/);
});

test("job filters use the shared responsive picker and stay outside selected job details", () => {
  const filters = source("features/academic-jobs/AcademicJobFilters.jsx");
  assert.match(filters, /<SearchableSelect\b/);
  assert.doesNotMatch(filters, /<select\b/);
  const page = source("pages/admin/AcademicJobsPage.jsx");
  assert.match(page, /<AcademicJobFilters[^>]*onChange=\{updateFilters\}/);
  assert.match(page, /<\/section>\s+<JobOutcomeModal\b/u);
  const detailsStart = page.indexOf('<JobOutcomeModal');
  assert.ok(detailsStart > 0);
  assert.doesNotMatch(page.slice(detailsStart), /<AcademicJobFilters/);
});

test("the latest finished job replaces the current card, without replaying old events", () => {
  const first = { id: "first", kind: "report.generate", status: "completed", finished_at: "2026-12-07T11:00:00Z" };
  const next = { id: "next", kind: "result.transition", status: "failed", finished_at: "2026-12-07T11:00:03Z" };
  const original = latestJobOutcome(null, first);
  assert.equal(original.job, first);
  const replacement = latestJobOutcome(original, next);
  assert.equal(replacement.job, next);
  assert.equal(replacement.dismissed, false);
  const dismissed = { ...replacement, dismissed: true };
  assert.equal(latestJobOutcome(dismissed, first), dismissed);
  assert.equal(latestJobOutcome(dismissed, { ...next }), dismissed);
  assert.equal(latestJobOutcome(dismissed, { ...next, status: "running" }), dismissed);
  assert.equal(latestJobOutcome(dismissed, { ...next, status: "completed", finished_at: "2026-12-07T11:01:00Z" }).dismissed, false);
});

test("completion copy distinguishes success, skips and failure", () => {
  assert.deepEqual(completionCopy({ kind: "import", status: "completed", successful_rows: 1 }), {
    title: "Bulk import completed", detail: "1 row imported.", tone: "success",
  });
  assert.deepEqual(completionCopy({ kind: "result.transition", status: "completed", target_status: "locked", class_name: "JSS 1", processed: 2, skipped: 1 }), {
    title: "Result locking finished with skips", detail: "JSS 1 · 2 succeeded · 1 skipped", tone: "warning",
  });
  assert.match(completionCopy({ kind: "report.generate", status: "failed" }).title, /Couldn’t finish/u);
  assert.equal(completionCopy({ kind: "import", status: "partially_completed", successful_rows: 1, failed_rows: 1 }).tone, "warning");
});

test("bulk job feedback is independent of the current page and rejection stays inline", () => {
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  assert.doesNotMatch(topbar, /useToast|useLocation|isJobWorkspace|showSuccess|showWarning/u);
  assert.match(topbar, /latestJobOutcome\(current, job\)/u);
  for (const [path, inlineError] of [
    ["features/academic-admin/BulkAcademicActionsWorkspace.jsx", "queueError"],
    ["features/academic-admin/ReportCardsWorkspace.jsx", "generationError"],
    ["pages/admin/BulkImportPage.jsx", "confirmError"],
    ["pages/admin/AcademicJobsPage.jsx", "retryIssue"],
  ]) {
    const page = source(path);
    assert.doesNotMatch(page, /JOB_FEEDBACK_TOAST/u);
    assert.match(page, new RegExp(String.raw`role="alert"[^>]*>\{${inlineError}`, "u"));
  }
});

test("queue confirmations respond during the request and do not wait on import history", () => {
  const imports = source("pages/admin/BulkImportPage.jsx");
  const confirm = imports.slice(imports.indexOf("const handleConfirm"), imports.indexOf("const handleDownloadResult"));
  assert.match(confirm, /setBusy\("confirm"\)[\s\S]*await bulkImportService.confirm[\s\S]*setConfirmOpen\(false\)[\s\S]*navigateSmooth/u);
  assert.doesNotMatch(confirm, /await loadJobs/u);
  assert.match(imports, /aria-busy=\{busy === "confirm"\}/u);
  const bulk = source("features/academic-admin/BulkAcademicActionsWorkspace.jsx");
  assert.match(bulk, /aria-busy=\{saving\}/u);
});


test("both job histories share softly squared filters and a confirmed completed-only cleanup", () => {
  const filters = source("features/academic-jobs/AcademicJobFilters.jsx");
  assert.match(filters, /buttonClassName="min-h-11 rounded-lg /u);
  const page = source("pages/admin/AcademicJobsPage.jsx");
  assert.match(page, /open=\{confirmClear\}/u);
  assert.match(page, /clearCompletedHistory\(apiCategory\)/u);
  assert.match(page, /Active and failed jobs stay/u);
});

test("View details is a local modal action, independent of list and outcome requests", () => {
  const page = source("pages/admin/AcademicJobsPage.jsx");
  assert.match(page, /setOpenJobId\(job.id\)/u);
  assert.match(page, /aria-haspopup="dialog"[\s\S]*?View details\s+<\/button>/u);
  assert.match(page, /useJobEvents\(refreshList\)/u);
  assert.match(page, /useJobEvents\(refreshDetails,/u);
  assert.match(page, /ttlMs: 30000, persist: false/u);
  const modal = source("features/academic-jobs/JobOutcomeModal.jsx");
  assert.match(modal, /if \(!open\) return null/u);
  assert.match(modal, /Loading outcomes/u);
  assert.match(modal, /Try again/u);
});


test("a delayed result transition with no targets is not announced as a success", () => {
  assert.deepEqual(completionCopy({ kind: "result.transition", status: "completed", target_status: "locked", total: 0 }), {
    title: "No eligible results",
    detail: "No approved results were available to lock.",
    tone: "warning",
  });
});

test("only server-authorized queued academic jobs offer cancellation", () => {
  for (const kind of ["result.reopen", "report.generate", "teacher_comment.draft"]) {
    assert.equal(canCancelAcademicJob({ id: "job", kind, status: "queued", can_cancel: true }), true);
  }
  assert.equal(canCancelAcademicJob({ id: "import", kind: "import", status: "queued", can_cancel: true }), false);
  assert.equal(canCancelAcademicJob({ id: "job", kind: "result.reopen", status: "running", can_cancel: true }), false);
  assert.equal(canCancelAcademicJob({ id: "job", kind: "result.reopen", status: "queued", can_cancel: false }), false);
  assert.equal(canCancelAcademicJob({ id: "job", kind: "result.reopen", status: "cancelled", can_cancel: true }), false);
  assert.equal(jobStatusLabel({ status: "cancelled" }), "Cancelled");
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  assert.match(topbar, /await jobsService\.cancel\(cancelTarget\.id\)/);
  assert.match(topbar, /It does not undo any saved work/);
  assert.match(topbar, /disabled=\{cancelling \|\| !canConfirmCancel\}/);
  assert.match(topbar, /role === "teacher" \? teacherCommentJobsService : academicJobsService/);
});

test("the Jobs popover uses the viewport-capped Dropdown as its only scroll area", () => {
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  const dropdown = source("components/ui/Dropdown.jsx");
  assert.match(topbar, /<ul className="divide-y divide-border">/);
  assert.doesNotMatch(topbar, /<ul[^>]*(?:overflow-y|max-h-)/);
  assert.match(dropdown, /overflow-y-auto overscroll-contain/);
  assert.match(dropdown, /\.\.\.placement/);
  const floating = source("components/ui/useFloatingMenu.js");
  assert.match(floating, /maxHeight: Math\.min\(maxHeight, next\.maxHeight\)/);
});

test("bulk report outcomes distinguish created, refreshed, and skipped drafts", () => {
  const job = { kind: "report.generate", status: "completed", processed: 8, refreshed: 3, skipped: 2 };
  assert.equal(reportGenerationCounts(job), "5 created · 3 refreshed · 2 skipped");
  assert.match(completionCopy(job).detail, /5 created · 3 refreshed · 2 skipped/u);
  assert.equal(reportGenerationCounts({ ...job, refreshed: null }), null);
  assert.equal(reportGenerationCounts({ ...job, status: "cancelled" }), null);
  assert.equal(reportGenerationCounts({ ...job, kind: "import" }), null);
});
