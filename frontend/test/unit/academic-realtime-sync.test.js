import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { createAcademicEventDeduper, createAcademicRefreshScheduler, isOwnAcademicChange, matchesAcademicChange } from "../../src/utils/academicRealtimeScope.js";
import { reconcileAdminResultDraft } from "../../src/features/academic-admin/academicResultDraft.js";
import { scoreDraftConflict, scoreFieldState, buildManualScores } from "../../src/pages/teacher/resultsWorkspace.js";

test("academic events match scoped visible workspace dimensions, including broad refreshes", () => {
  const scope = { domains: ["results"], classId: "class", termId: "term", studentId: "student" };
  assert.equal(matchesAcademicChange({ domains: ["results"], class_ids: ["other", "class"], term_ids: ["term"] }, scope), true);
  assert.equal(matchesAcademicChange({ domains: ["results"], class_ids: [], term_ids: [] }, scope), true);
  assert.equal(matchesAcademicChange({ domains: ["results"], student_ids: ["unrelated"] }, scope), false);
  assert.equal(matchesAcademicChange({ domains: ["results"], term_ids: ["old"] }, scope), false);
  assert.equal(matchesAcademicChange({ domains: ["broadsheet"] }, scope), false);
});

test("duplicate event IDs are bounded and debounce preserves a hidden-tab reconciliation", () => {
  const dup = createAcademicEventDeduper(2);
  assert.equal(dup("one"), false);
  assert.equal(dup("one"), true);
  dup("two"); dup("three");
  assert.equal(dup("one"), false);
  let visible = false;
  let calls = 0;
  const timers = new Map();
  const scheduler = createAcademicRefreshScheduler({
    refresh: () => { calls++; },
    visible: () => visible,
    setTimer: (run) => { timers.set(1, run); return 1; },
    clearTimer: (timer) => timers.delete(timer),
  });
  scheduler.schedule(); scheduler.schedule();
  assert.equal(timers.size, 0);
  visible = true;
  scheduler.flush(); scheduler.schedule();
  assert.equal(timers.size, 1);
  timers.get(1)();
  assert.equal(calls, 1);
  scheduler.schedule(); scheduler.stop();
  assert.equal(timers.size, 0);
});

const component = { id: "manual", is_examinable: false, maximum_score: 30 };
const result = (manual, other, status = "draft", overrides) => ({
  status, components: [{ assessment_component_id: "manual", score: manual, ...overrides }, { assessment_component_id: "other", score: other }],
});

test("teacher drafts survive unrelated server updates; matching score changes and locks conflict", () => {
  const base = scoreFieldState(component, result(5, 20));
  assert.equal(scoreDraftConflict(base, component, result(5, 21)), false);
  assert.equal(scoreDraftConflict(base, component, result(6, 20)), true);
  assert.equal(scoreDraftConflict(base, component, result(5, 20, "locked")), true);
  assert.equal(scoreDraftConflict(base, component, result(5, 20, "draft", { is_tma_managed: true })), true);
  assert.deepEqual(buildManualScores("s", [component, { ...component, id: "other" }], { "s:manual": "7" }, result(5, 21)),
    [{ assessment_component_id: "manual", score: 7 }]);
});

test("admin draft merges clean fields but blocks dirty overlap and server locks", () => {
  const base = { component_scores: { manual: "8", other: 20 }, cbt_changes: {}, serverResult: result(5, 20) };
  const next = reconcileAdminResultDraft(base, result(5, 21));
  assert.deepEqual(next.component_scores, { manual: "8", other: 21 });
  assert.deepEqual(next.conflicts, []);
  assert.deepEqual(reconcileAdminResultDraft(next, result(7, 22)).conflicts, ["manual"]);
  assert.equal(reconcileAdminResultDraft(next, result(5, 21, "locked")).conflictBlocked, true);
});

test("shared realtime hook subscribes and cleans up without creating another socket or polling", () => {
  const source = readFileSync(new URL("../../src/hooks/useAcademicRealtime.js", import.meta.url), "utf8");
  assert.match(source, /realtimeClient.subscribe\("academic.changed"/);
  assert.match(source, /status === "reconnected"/);
  assert.match(source, /stopEvent\(\);\s+stopConnection\(\);/);
  assert.doesNotMatch(source, /new WebSocket|new RealtimeClient|setInterval/);
});

test("drawer, results and published report previews reject obsolete academic requests", () => {
  const src = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");
  const drawer = src("pages/teacher/TeacherBroadsheetResultPage.jsx");
  assert.match(drawer, /!controller.signal.aborted/);
  assert.match(drawer, /classId, termId, studentId/);
  assert.match(drawer, /return \(\) => controller.abort\(\)/);
  assert.match(drawer, /classId, sessionId, termId, requestKey, version/);
  const results = src("pages/teacher/ResultsPage.jsx");
  assert.match(results, /generation === requestGeneration.current/);
  assert.match(results, /generationAtSave !== requestGeneration.current/);
  const preview = src("components/shared/useReportCardPreview.js");
  assert.match(preview, /if \(controller.signal.aborted\) return/);
  assert.match(preview, /status\).toLowerCase\(\) !== "published"/);
});

test("only an exact local score-only request echo is ignored", () => {
  const own = new Set(["our-request"]);
  assert.equal(isOwnAcademicChange({ origin_request_id: "our-request", roster_changed: false }, own), true);
  assert.equal(isOwnAcademicChange({ origin_request_id: "other-device", roster_changed: false }, own), false);
  assert.equal(isOwnAcademicChange({ origin_request_id: "our-request", roster_changed: true }, own), false);
  assert.equal(isOwnAcademicChange({ origin_request_id: "our-request" }, own), false);
});
