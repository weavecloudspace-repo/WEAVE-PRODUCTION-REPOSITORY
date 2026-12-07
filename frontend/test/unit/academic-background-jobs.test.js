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
  assert.match(topbar, /if \(!jobs.length\) return null/);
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
