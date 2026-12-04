import assert from "node:assert/strict";
import test from "node:test";
import { reportReadinessConflicts } from "../../src/features/academic-admin/reportReadinessConflicts.js";

test("only server-confirmed ready rows have no conflict action", () => {
  assert.equal(reportReadinessConflicts(null), null);
  assert.equal(reportReadinessConflicts({ report_readiness: "ready", principal_comment_status: "manual" }), null);
});

test("separates unlocked subjects from teacher comment conflicts without treating manual principal comments as blockers", () => {
  assert.deepEqual(reportReadinessConflicts({
    report_readiness: "waiting_for_results",
    results_readiness: "incomplete",
    submitted_count: 0,
    expected_count: 2,
    missing_subject_names: ["Basic Science", "Mathematics"],
    teacher_comment_status: "needs_review",
    principal_comment_status: "manual",
  }), {
    results: { locked: 0, expected: 2, subjects: ["Basic Science", "Mathematics"] },
    teacherComment: "needs_review",
  });
});

test("locked results with a missing comment show only a comment conflict", () => {
  assert.deepEqual(reportReadinessConflicts({
    report_readiness: "override_required",
    results_readiness: "complete",
    teacher_comment_status: "missing",
    missing_subject_names: [],
  }), { results: null, teacherComment: "missing" });
});

test("readiness can explain zero expected subjects without fabricating a missing subject name", () => {
  assert.deepEqual(reportReadinessConflicts({
    report_readiness: "waiting_for_results",
    results_readiness: "incomplete",
    submitted_count: 0,
    expected_count: 0,
    teacher_comment_status: "submitted_or_overridden",
  }), { results: { locked: 0, expected: 0, subjects: [] }, teacherComment: null });
});
