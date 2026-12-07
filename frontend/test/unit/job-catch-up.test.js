import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  catchUpItems,
  countsAsNoticeActivity,
  outcomeKey,
  receiptForJob,
} from "../../src/features/academic-jobs/jobCatchUp.js";

const time = "2026-12-07T12:30:00.123456+00:00";
const completed = (source, id, status = "completed", finished_at = time) => ({
  source,
  job_id: id,
  finished_at,
  job: { id, kind: "result.reopen", status },
});

test("catch-up orders failures first and excludes exactly those attempts already noticed", () => {
  const success = completed("academic", "same");
  const failure = completed("academic", "same", "failed", "2026-12-07T12:30:00.123454Z");
  const imported = completed("import", "same");
  const excluded = new Set([outcomeKey(success)]);
  const result = catchUpItems([success, imported, failure, failure], excluded);
  assert.deepEqual(result.map(({ job }) => [job.kind, job.status]), [["result.reopen", "failed"], ["import", "completed"]]);
  assert.equal(result[1].receipt.finished_at, time);
});

test("receipts preserve exact timestamps while deduping equivalent UTC formatting", () => {
  const job = { id: "1", kind: "import", completed_at: time, updated_at: "2026-12-07T12:31:00Z" };
  const receipt = receiptForJob(job);
  assert.deepEqual(receipt, { source: "import", job_id: "1", finished_at: time });
  assert.equal(outcomeKey(receipt), outcomeKey({ ...receipt, finished_at: "2026-12-07T12:30:00.123456Z" }));
  assert.notEqual(outcomeKey(receipt), outcomeKey({ ...receipt, finished_at: "2026-12-07T12:30:00.123457Z" }));
  assert.equal(receiptForJob({ id: "1", kind: "result.reopen", updated_at: time }), null);
});

test("an automatic close can acknowledge only real activity while visible and focused", () => {
  assert.equal(countsAsNoticeActivity({ isTrusted: true }, { visible: true, focused: true }), true);
  assert.equal(countsAsNoticeActivity({ isTrusted: false }, { visible: true, focused: true }), false);
  assert.equal(countsAsNoticeActivity({ isTrusted: true }, { visible: false, focused: true }), false);
  assert.equal(countsAsNoticeActivity({ isTrusted: true }, { visible: true, focused: false }), false);
});

test("catch-up caps each acknowledgement batch at twenty and ignores invalid or nonterminal items", () => {
  const jobs = Array.from({ length: 24 }, (_, id) => completed("academic", String(id)));
  assert.equal(catchUpItems([completed("academic", "active", "running"), ...jobs], new Set()).length, 20);
  assert.equal(catchUpItems([completed("invalid", "unknown"), completed("academic", "active", "running")], new Set()).length, 0);
});

test("dashboard catch-up uses existing responsive modal and needs no polling or sound", () => {
  const read = (name) => readFileSync(new URL(`../../src/features/academic-jobs/${name}`, import.meta.url), "utf8");
  assert.match(read("JobCatchUpModal.jsx"), /placement="bottom"/);
  assert.match(read("JobCatchUpModal.jsx"), /closeOnOverlay=\{false\}/);
  assert.match(read("JobCatchUpModal.jsx"), /onClick=\{\(\) => onView\(receipt\)\}/);
  assert.match(read("useJobCatchUp.js"), /acknowledge\(\[receipt\]\)/);
  assert.match(read("useJobCatchUp.js"), /acknowledge\(items.map/);
  assert.doesNotMatch(read("JobCatchUpModal.jsx"), /Sound|Mark as seen/);
  assert.match(read("useJobCatchUp.js"), /status === "reconnected"/);
  assert.doesNotMatch(read("useJobCatchUp.js"), /setInterval|setTimeout/);
  assert.match(read("JobCompletionNotice.jsx"), /8000/);
});

test("catch-up keeps the tenant theme by resolving the portal from its own anchor", () => {
  const source = readFileSync(new URL("../../src/features/academic-jobs/JobCatchUpModal.jsx", import.meta.url), "utf8");
  assert.match(source, /anchorRef\.current\?\.closest\('\[data-tenant-branding-scope="true"\]'\)/);
  assert.match(source, /\n\s*host,\n/);
});
