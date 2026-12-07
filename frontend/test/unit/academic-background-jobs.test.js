import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  importJobForDisplay,
  isActiveJob,
  jobLabel,
  jobPath,
  jobProgress,
  jobStatusLabel,
} from "../../src/features/academic-jobs/jobDisplay.js";

import { completionCopy, isJobWorkspace, JOB_FEEDBACK_TOAST } from "../../src/features/academic-jobs/jobCompletion.js";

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
  for (const kind of ["result.reopen", "result.transition", "report.publish", "report.archive", "report.reopen"]) {
    assert.ok(bulk.includes(`academicJobsService.enqueue("${kind}"`), kind);
  }
  assert.doesNotMatch(bulk, /bulkAcademicService\./);
  const cards = source("features/academic-admin/ReportCardsWorkspace.jsx");
  assert.match(cards, /generationTarget === "class"\) \{\s+const queued = await academicJobsService.enqueue\("report.generate"/u);
  assert.match(cards, /reportCardService.generateReportCard\(payload\)/u);
});

test("active-only jobs listen for WebSocket events and reconnect without polling", () => {
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  assert.match(topbar, /active: true/);
  assert.match(topbar, /setInlineCompletion\(null\), 1200/u);
  assert.match(topbar, /if \(!jobs.length && !buttonCompletion && !checkingCount\) return null/);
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
  assert.match(page, /<\/section>\s+\{showDetails \? \(/);
  const detailsStart = page.indexOf('<section aria-labelledby="selected-academic-job-heading"');
  assert.ok(detailsStart > 0);
  assert.doesNotMatch(page.slice(detailsStart), /<AcademicJobFilters/);
});

test("completion is quiet on its own workspace but follows admins to other dashboard areas", () => {
  const report = { kind: "report.generate" };
  const result = { kind: "result.transition" };
  const importJob = { kind: "import" };
  assert.equal(isJobWorkspace("/admin/imports/process/import-42", importJob), true);
  assert.equal(isJobWorkspace("/admin/imports/history", importJob), true);
  assert.equal(isJobWorkspace("/admin/tma", importJob), false);
  assert.equal(isJobWorkspace("/admin/academic/report-cards/", report), true);
  assert.equal(isJobWorkspace("/admin/academic/report-cards/jobs", report), true);
  assert.equal(isJobWorkspace("/admin/academic/results", report), false);
  assert.equal(isJobWorkspace("/admin/academic/results/jobs", result), true);
  assert.equal(isJobWorkspace("/admin/academic/results/broadsheet", result), false);
});

test("completion copy reports actual outcomes and queue feedback has its own dwell", () => {
  assert.deepEqual(completionCopy({ kind: "import", successful_rows: 1 }), {
    title: "Bulk import completed", detail: "1 row imported.",
  });
  assert.deepEqual(completionCopy({ kind: "result.transition", target_status: "locked", class_name: "JSS 1", processed: 2, skipped: 1 }), {
    title: "Result locking finished", detail: "JSS 1 · 2 succeeded · 1 skipped",
  });
  assert.equal(completionCopy({ kind: "report.generate", processed: 0 }).detail, "0 succeeded · 0 skipped");
  assert.deepEqual(JOB_FEEDBACK_TOAST, { duration: 5000, jobFeedback: true });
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
  assert.match(page, /clearCompletedHistory\(category\)/u);
  assert.match(page, /Active and failed jobs stay/u);
});
