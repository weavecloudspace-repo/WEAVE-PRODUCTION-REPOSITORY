import assert from "node:assert/strict";
import { test } from "node:test";

import { teacherBroadsheetCommentTotals } from "../../src/features/report-comments/teacherBroadsheetCommentTotals.js";

test("Broadsheet totals count the whole scoped roster, including students beyond page one", () => {
  const rows = [
    ...Array.from({ length: 50 }, () => ({ academic_ready: true, comment_status: "submitted" })),
    { academic_ready: true, comment_status: "draft" },
    { academic_ready: false, comment_status: "needs_review" },
    { academic_ready: true, comment_status: "ready_for_comment", has_admin_override: true },
  ];
  assert.deepEqual(teacherBroadsheetCommentTotals(rows), {
    students_requiring_comments: 1,
    draft_comments: 1,
    submitted_comments: 50,
    needs_review_comments: 0,
    comment_completion_percent: "98.04",
  });
  assert.deepEqual(teacherBroadsheetCommentTotals([]), {
    students_requiring_comments: 0,
    draft_comments: 0,
    submitted_comments: 0,
    needs_review_comments: 0,
    comment_completion_percent: "0.00",
  });
});

test("class counts are independent and completion matches the dashboard's half-even rounding", () => {
  const classOne = [
    { academic_ready: true, comment_status: "submitted" },
    ...Array.from({ length: 31 }, () => ({ academic_ready: true, comment_status: "ready_for_comment" })),
  ];
  const classTwo = [{ academic_ready: false, comment_status: "draft" }];
  assert.equal(teacherBroadsheetCommentTotals(classOne).comment_completion_percent, "3.12");
  assert.equal(teacherBroadsheetCommentTotals(classOne).draft_comments, 0);
  assert.equal(teacherBroadsheetCommentTotals(classTwo).draft_comments, 1);
  assert.equal(teacherBroadsheetCommentTotals(classTwo).students_requiring_comments, 0);
  assert.equal(teacherBroadsheetCommentTotals(classTwo).comment_completion_percent, "0.00");
});


test("active overrides never add teacher work or count as submissions; withdrawal restores work", () => {
  const reviewed = { academic_ready: true, comment_status: "needs_review", has_admin_override: true };
  const coveredSubmission = { academic_ready: true, comment_status: "submitted", has_admin_override: true };
  const otherClass = [
    { academic_ready: true, comment_status: "submitted" },
    { academic_ready: false, comment_status: "submitted" },
  ];
  const selectedClass = [reviewed, coveredSubmission];
  assert.equal(teacherBroadsheetCommentTotals(selectedClass).students_requiring_comments, 0);
  assert.equal(teacherBroadsheetCommentTotals(selectedClass).submitted_comments, 0);
  assert.equal(teacherBroadsheetCommentTotals(selectedClass).comment_completion_percent, "0.00");
  assert.equal(teacherBroadsheetCommentTotals(otherClass).comment_completion_percent, "100.00");
  const withdrawn = [{ ...reviewed, has_admin_override: false }, coveredSubmission];
  assert.deepEqual(teacherBroadsheetCommentTotals([...withdrawn, ...otherClass]), {
    students_requiring_comments: 1,
    draft_comments: 0,
    submitted_comments: 2,
    needs_review_comments: 1,
    comment_completion_percent: "50.00",
  });
  assert.equal(reviewed.comment_status, "needs_review");
});
