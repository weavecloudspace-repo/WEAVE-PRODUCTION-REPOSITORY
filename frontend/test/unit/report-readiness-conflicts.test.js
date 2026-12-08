import assert from "node:assert/strict";
import test from "node:test";
import { displayTeacherCommentStatus, filterStudentCommentRows } from "../../src/features/report-comments/filterStudentCommentRows.js";
import { reportReadinessConflicts, teacherReadinessConflicts } from "../../src/features/academic-admin/reportReadinessConflicts.js";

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

test("Broadsheet owns conflict and override actions; Reports links back without moving generation", async () => {
  const { readFile } = await import("node:fs/promises");
  const read = (path) => readFile(new URL(`../../src/${path}`, import.meta.url), "utf8");
  const [broadsheet, menu, reports, workflow] = await Promise.all([
    read("pages/admin/AdminStudentBroadsheetPage.jsx"),
    read("features/academic-admin/ReadinessRowMenu.jsx"),
    read("features/academic-admin/ReportCardsWorkspace.jsx"),
    read("pages/admin/AcademicWorkflowPage.jsx"),
  ]);
  assert.match(broadsheet, /<ReadinessRowMenu/);
  assert.match(broadsheet, /label: "View conflicts"/);
  assert.match(broadsheet, /label: "Override comment"/);
  assert.match(broadsheet, /overrideTeacherComment/);
  assert.match(menu, /<Dropdown\s+strategy="fixed"/);
  assert.match(menu, /aria-haspopup="menu"/);
  assert.match(reports, /Review in Broadsheet/);
  assert.doesNotMatch(reports, /overrideTeacherComment/);
  assert.match(workflow, /"ready"\)[\s\S]*?results\/broadsheet/);
});

test("class teachers see the locked results and missing subjects without admin override conflicts", () => {
  assert.deepEqual(teacherReadinessConflicts({
    academic_ready: false,
    locked_count: 1,
    expected_count: 2,
    missing_subject_names: ["Mathematics", ""],
    comment_status: "missing",
  }), {
    results: { locked: 1, expected: 2, subjects: ["Mathematics"] },
    teacherComment: null,
    performanceUnavailable: false,
  });
  assert.equal(teacherReadinessConflicts({ academic_ready: true }), null);
  assert.equal(teacherReadinessConflicts({ academic_ready: false }), null);
  assert.equal(teacherReadinessConflicts({
    academic_ready: false, locked_count: 2, expected_count: 2,
  }).performanceUnavailable, true);
  assert.equal(teacherReadinessConflicts({
    academic_ready: false, locked_count: 0, expected_count: 0,
  }).performanceUnavailable, false);
});

test("teacher status composes with student search before the roster is paginated", () => {
  const rows = [
    { student_name: "Ada", admission_number: "A-1", comment_status: "draft" },
    { student_name: "Ada", admission_number: "A-2", comment_status: "submitted" },
    { student_name: "Kemi", admission_number: "A-3", comment_status: "draft" },
  ];
  assert.deepEqual(filterStudentCommentRows(rows, " Ada ", "draft"), [rows[0]]);
  assert.deepEqual(filterStudentCommentRows(rows, "a-2"), [rows[1]]);
  assert.deepEqual(filterStudentCommentRows(rows, "", "draft"), [rows[0], rows[2]]);
  assert.equal(filterStudentCommentRows(rows), rows);
});

test("comment labels and filters distinguish missing comments from results and admin overrides", () => {
  const rows = [
    { comment_status: "ready_for_comment" }, { comment_status: "waiting_for_results" },
    { comment_status: "draft" }, { comment_status: "submitted" }, { comment_status: "needs_review" },
    { comment_status: "ready_for_comment", has_admin_override: true },
  ];
  assert.deepEqual(rows.map(displayTeacherCommentStatus),
    ["not_started", "not_started", "draft", "submitted", "needs_review", "admin_override"]);
  assert.deepEqual(filterStudentCommentRows(rows, "", "needs_attention"), [rows[0], rows[1], rows[2], rows[4]]);
  assert.deepEqual(filterStudentCommentRows(rows, "", "admin_override"), [rows[5]]);
});
