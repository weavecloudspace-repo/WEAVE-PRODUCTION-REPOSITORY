import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { completionCopy } from "../../src/features/academic-jobs/jobCompletion.js";
import { isTeacherCommentJob, jobLabel, jobPath, jobStatusLabel } from "../../src/features/academic-jobs/jobDisplay.js";
import { jobOutcomeCopy } from "../../src/features/academic-jobs/jobOutcomeDisplay.js";

const source = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("teacher comment jobs distinguish drafting from submission and use their own history", () => {
  const job = { id: "a&b", kind: "teacher_comment.draft", status: "completed", processed: 2, skipped: 1 };
  assert.equal(jobLabel(job), "Draft class comments");
  assert.equal(jobPath(job), "/teacher/student-comments/jobs?job=a%26b&details=1");
  assert.deepEqual(completionCopy(job), {
    title: "Comment drafting finished",
    detail: "2 drafted · 1 skipped",
    tone: "warning",
  });
  assert.equal(jobStatusLabel({ ...job, processed: 0 }), "No drafts created");
  assert.equal(jobOutcomeCopy(job, { status: "processed" }).message, "Comment saved as a draft");
  const submitJob = { ...job, kind: "teacher_comment.submit" };
  assert.equal(isTeacherCommentJob(submitJob), true);
  assert.equal(isTeacherCommentJob({ kind: "report.generate" }), false);
  assert.equal(jobPath(submitJob), jobPath(job));
  assert.equal(jobLabel(submitJob), "Submit class comment drafts");
  assert.equal(jobStatusLabel({ ...submitJob, processed: 0 }), "No drafts submitted");
  assert.deepEqual(completionCopy(submitJob), {
    title: "Comment submission finished",
    detail: "2 submitted · 1 skipped",
    tone: "warning",
  });
  assert.equal(jobOutcomeCopy(submitJob, { status: "processed" }).message, "Comment submitted");
});

test("class scope is confirmed before enqueue, and teacher history shares job details and clear action", () => {
  const actions = source("features/academic-jobs/TeacherCommentJobActions.jsx");
  assert.match(actions, /title: "Create comment drafts\?"/);
  assert.match(actions, /title: "Submit existing comment drafts\?"/);
  assert.match(actions, /kind: "teacher_comment\.draft",\s*flag: "enabled"/);
  assert.match(actions, /kind: "teacher_comment\.submit",\s*flag: "submission_enabled"/);
  assert.match(actions, /New drafts and drafts edited after queueing are not submitted/);
  assert.match(actions, /enqueue\(confirmation\.action\.kind, confirmation\.scope\)/);
  assert.match(actions, /> Bulk actions/);
  assert.match(actions, /<Dropdown/);
  assert.match(actions, /role="menuitem"/);
  assert.match(actions, /Unavailable/);
  assert.doesNotMatch(actions, /sm:grid-cols-2/);
  assert.match(actions, /aren't available|are not available/);
  assert.match(actions, /scope: \{ class_id: classId, academic_session_id: sessionId, academic_term_id: termId \}/);
  const routes = source("routes/teacherRoutes.jsx");
  assert.match(routes, /<TeacherClassDutyRoute[\s\S]*?path="\/teacher\/student-comments\/jobs"[\s\S]*?<TeacherCommentJobsPage/);
  const history = source("pages/admin/AcademicJobsPage.jsx");
  assert.match(history, /isTeacher \? teacherCommentJobsService : academicJobsService/);
  assert.match(history, /clearCompletedHistory\(apiCategory\)/);
  assert.match(history, /This does not remove any student comments/);
  const topbar = source("features/academic-jobs/TopbarJobs.jsx");
  assert.match(topbar, /role === "teacher" \? teacherCommentJobsService : academicJobsService/);
  assert.match(topbar, /isTeacherCommentJob\(outcome\)/);
  const teacherHistory = source("pages/teacher/TeacherCommentJobsPage.jsx");
  assert.match(teacherHistory, /kind === "teacher_comment\.submit" \? access\.submission_enabled : access\.enabled/);
  const catchUp = source("features/academic-jobs/useJobCatchUp.js");
  assert.match(catchUp, /role === "teacher" \? TEACHER_ROOT : ROOT/);
});

test("teacher job API never sends job reads, retries or clears to the admin namespace", async () => {
  const apiSource = source("services/academicJobsService.js")
    .replace(/^import[^\n]+\n/gm, "");
  const calls = [];
  const result = (method) => (path, body) => {
    calls.push({ method, path, body });
    return Promise.resolve({ id: "job-1", status: "queued" });
  };
  const browser = { dispatchEvent() {}, sessionStorage: { getItem: () => null, setItem() {}, removeItem() {} } };
  const inject = new Function("api", "authSession", "window", "rememberJobAcknowledgement", `${apiSource.replaceAll("export ", "")}\nreturn { teacherCommentJobsService, academicJobsService };`);
  const { teacherCommentJobsService: teacher, academicJobsService: admin } = inject(
    { get: result("GET"), post: result("POST"), delete: result("DELETE") },
    { getUser: () => ({ tenant_id: "s", id: "t" }) },
    browser,
    () => {},
  );
  const scope = { class_id: "a", academic_session_id: "b", academic_term_id: "c" };
  await teacher.capability();
  await teacher.list({ active: true });
  await teacher.enqueue("teacher_comment.draft", scope);
  await teacher.enqueue("teacher_comment.submit", scope);
  await teacher.detail("job-1");
  await teacher.retry("job-1");
  await teacher.clearCompletedHistory();
  assert.ok(calls.every(({ path }) => path.startsWith("/teachers/me/student-comments/jobs")));
  assert.equal(calls[2].body.kind, "teacher_comment.draft");
  assert.deepEqual(calls[2].body.payload, scope);
  assert.match(calls[2].body.request_id, /[0-9a-f-]{36}/);
  assert.equal(calls[3].body.kind, "teacher_comment.submit");
  assert.deepEqual(calls[3].body.payload, scope);
  assert.equal(calls[6].method, "DELETE");
  await admin.list({ category: "results" });
  assert.match(calls[7].path, /^\/tenant-admin\/academic\/jobs\?.*category=results/);
});

test("teacher job completion quietly refreshes rows and KPIs only for the visible scope", () => {
  const page = source("pages/teacher/TeacherStudentCommentsPage.jsx");
  const handler = page.slice(page.indexOf("const onFinished ="), page.indexOf("const classOptions ="));
  assert.match(page, /getTeacherCommentScope\(\)/);
  assert.doesNotMatch(page, /getTeacherCommentSummary\(/);
  assert.match(page, /rosterData\?\.key === resultScope \? rosterData : null/);
  assert.match(page, /teacherBroadsheetCommentTotals\(scopedRoster\.rows\)/);
  assert.match(handler, /detail\.class_id === classId/);
  assert.match(handler, /detail\.academic_session_id === sessionId && detail\.academic_term_id === termId/);
  assert.match(handler, /if \(sameScope\) void reloadBroadsheet\(\{ quiet: true \}\)/);
  assert.match(handler, /TEACHER_COMMENT_JOB_FINISHED/);
  assert.doesNotMatch(handler, /processed|location\.reload|setPage|setClassId|setTermId/);
});
