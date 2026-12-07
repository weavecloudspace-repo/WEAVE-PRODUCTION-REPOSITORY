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

test("the readiness table uses one anchored menu without changing action eligibility", async () => {
  const { readFile } = await import("node:fs/promises");
  const read = (name) => readFile(new URL(`../../src/features/academic-admin/${name}`, import.meta.url), "utf8");
  const [workspace, css] = await Promise.all([read("ReportCardsWorkspace.jsx"), read("reportReadinessTable.css")]);
  const table = workspace.split("function ReadinessTable")[1].split("function OverrideModal")[0];
  assert.doesNotMatch(table, /min-w-\[1060px\]|overflow-x-auto/);
  const actions = table.split('className="report-readiness-actions"')[1].split("</td>")[0];
  assert.match(actions, /<ReadinessRowMenu/);
  assert.match(actions, /item.report_readiness !== "ready"/);
  assert.match(actions, /canOverride/);
  assert.match(actions, /View conflicts/);
  assert.doesNotMatch(actions, /<Button/);
  assert.match(workspace, /<Dropdown\s+strategy="fixed"/);
  assert.match(workspace, /aria-haspopup="menu"/);
  assert.match(actions, /onOverride\(item\)/);
  assert.match(css, /@container report-readiness \(max-width: 800px\)/);
  assert.match(css, /report-readiness-actions[\s\S]*?grid-column: 1 \/ -1/);
});
