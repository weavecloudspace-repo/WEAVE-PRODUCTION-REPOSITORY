import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const sourceRoot = path.dirname(fileURLToPath(import.meta.url));
const readSource = (...segments) =>
  fs.readFileSync(path.join(sourceRoot, ...segments), "utf8");

test("student service uses only canonical placement contracts", () => {
  const service = readSource("services", "studentService.js");

  assert.match(service, /\/tenant-admin\/students\/class-placement/);
  assert.match(service, /\/placement-history/);
  assert.match(service, /\/placement-impact-preview/);
  assert.match(service, /\/reassign-class/);
  assert.match(service, /\/reassign-academic-level/);
  assert.doesNotMatch(service, /assignClassBatch/);
  assert.doesNotMatch(service, /changeStudentClass/);
  assert.doesNotMatch(service, /batch-class-assignment/);
  assert.doesNotMatch(service, /class-change/);
});

test("student self profile is hydrated from the derived term academic context", () => {
  const service = readSource("services", "studentService.js");

  assert.match(service, /\/students\/me\/academic-context/);
  assert.match(service, /department_name/);
  assert.match(service, /classArmWithDepartment/);
});

test("student directory keeps placement and reassignment responsibilities separate", () => {
  const directory = readSource("pages", "admin", "StudentDirectoryPage.jsx");
  const placementPage = readSource("pages", "admin", "StudentClassPlacementPage.jsx");

  assert.match(directory, /getPlacementHistory/);
  assert.match(directory, /previewPlacementImpact/);
  assert.match(directory, /reassignStudentClass/);
  assert.match(directory, /reassignStudentAcademicLevel/);
  assert.doesNotMatch(directory, /assignClassBatch/);
  assert.match(placementPage, /unassignedClass:\s*true/);
  assert.match(placementPage, /placeStudents/);
});

test("Edit Student offers safe first-class placement without using reassignment", () => {
  const directory = readSource("pages", "admin", "StudentDirectoryPage.jsx");

  assert.match(directory, /needsInitialClassPlacement\(editState\.student\)/);
  assert.match(directory, /eligibleInitialPlacementClasses\(classes, editState\?\.student\?\.academic_level_id\)/);
  assert.match(directory, /canPlaceStudentInClass\(student, initialPlacementSession\)/);
  assert.match(directory, /studentService\.placeStudents\(\{/);
  assert.match(directory, /student_ids:\s*\[student\.id\]/);
  assert.match(directory, /initialClassId:\s*""/);
  assert.match(directory, /profileChanged/);
  assert.match(directory, /Assign class \(optional\)/);
  assert.match(directory, /disabled=\{placementDisabled \|\| Boolean\(student\.upcoming_enrollment\) \|\| !student\.class_id\}/);
});

test("class placement UI exposes only the current open session and paginates the unassigned roster", () => {
  const source = readSource("pages", "admin", "StudentClassPlacementPage.jsx");

  assert.match(source, /item\.is_current/);
  assert.match(source, /toLowerCase\(\) === "open"/);
  assert.match(source, /const PAGE_SIZE = 100/);
  assert.match(source, /skip:\s*\(page - 1\) \* PAGE_SIZE/);
  assert.match(source, /limit:\s*PAGE_SIZE/);
  assert.match(source, /setPage\(1\)/);
  assert.match(source, /setTargetClassId\(""\)/);
  assert.match(source, /\[levelId, sessionId\]/);
  assert.match(source, /\[search\]/);
});

test("report-card workspace uses authoritative readiness and audited teacher overrides", () => {
  const workspace = readSource(
    "features",
    "academic-admin",
    "ReportCardsWorkspace.jsx",
  );

  assert.match(workspace, /report_readiness !== "ready"/);
  const broadsheet = readSource("pages", "admin", "AdminStudentBroadsheetPage.jsx");
  const override = readSource("features", "academic-admin", "TeacherCommentOverrideModal.jsx");
  assert.match(broadsheet, /teacher_comment_status/);
  assert.match(broadsheet, /overrideTeacherComment/);
  assert.match(override, /Audit reason/);
  assert.match(workspace, /apply_default_principal_template/);
  assert.match(workspace, /principal_template_id/);
  assert.match(workspace, /reportCardActionOptions\(card.status, reportActionFlags\(card\)\)/);
  const actions = readSource("features", "academic-admin", "reportCardActionOptions.js");
  assert.match(actions, /Create editable revision/);
  assert.match(workspace, /Regenerate draft/);
  assert.doesNotMatch(workspace, /generate_for_class/);
});

test("class report generation lives in Bulk Operations and uses the principal defaults", () => {
  const bulk = readSource("features", "academic-admin", "BulkAcademicActionsWorkspace.jsx");
  assert.match(bulk, /Generate class report cards/);
  assert.match(bulk, /enqueue\("report.generate", \{[\s\S]*?apply_default_principal_template: true/);
  const workspace = readSource("features", "academic-admin", "ReportCardsWorkspace.jsx");
  assert.doesNotMatch(workspace, /Generation target|Entire class|enqueue\("report.generate"/);
  assert.match(workspace, /<ReportCardStudentSearch/);
  assert.match(workspace, /payload\.apply_default_principal_template = true/);
});

test("report-card autocomplete delegates to the existing class-and-period scoped overview", () => {
  const picker = readSource("features", "academic-admin", "ReportCardStudentSearch.jsx");
  assert.match(picker, /getClassOverview\(\{\s*class_id: classId,\s*academic_session_id: sessionId,\s*academic_term_id: termId,\s*search,\s*limit: LIMIT,/u);
  assert.match(picker, /controller\.abort\(\)/);
  assert.match(picker, /Name or admission number/);
  assert.match(picker, /role="combobox"/);
});

test("individual principal comment choices are scoped to calculated performance", () => {
  const workspace = readSource(
    "features",
    "academic-admin",
    "ReportCardsWorkspace.jsx",
  );

  assert.match(workspace, /templatesForPerformance/);
  assert.match(workspace, /performance_percentage/);
  assert.match(workspace, /minimum_score/);
  assert.match(workspace, /maximum_score/);
  assert.match(workspace, /principalEditor\.card\.average_score/);
  assert.match(workspace, /Use my performance-range default/);
});

test("teacher Broadsheet exposes read-only results and comments but no score-entry authority", () => {
  const routes = readSource("routes", "teacherRoutes.jsx");
  const nav = readSource("components", "layout", "navConfig.js");
  const guide = readSource("features", "guides", "roleGuideConfig.js");

  assert.match(routes, /student-comments/);
  assert.match(routes, /comment-templates/);
  const broadsheet = readSource("pages", "teacher", "TeacherStudentCommentsPage.jsx");
  assert.match(nav, /label:\s*"Broadsheet"/);
  assert.match(routes, /student-comments\/:studentId\/result/);
  assert.match(broadsheet, /View Result/);
  assert.doesNotMatch(broadsheet, /min-w-\[860px\]|<br \/>/);
  const resultAction = broadsheet.split('aria-label={`View result for')[1].split('</td>')[0];
  assert.doesNotMatch(resultAction, /openEditor/);
  assert.match(broadsheet, /onClick=\{\(\) => openEditor\(row\)\}/);
  assert.doesNotMatch(broadsheet, /<h1\b/); // DashboardLayout owns the page title.
  assert.match(broadsheet, /<BroadsheetRosterIdentity/);
  const portrait = readSource("pages", "teacher", "BroadsheetStudentPortrait.jsx");
  assert.match(portrait, /<PersonIdentity/);
  assert.doesNotMatch(portrait, /setTimeout/); // A slow native image does not need fallback.

  assert.match(broadsheet, /Review comment/);
  assert.match(broadsheet, /Write comment/);
  assert.match(nav, /My Comment Templates/);
  assert.match(guide, /Review results and comments in Broadsheet/);
  assert.doesNotMatch(routes, /score-entry/);
  assert.doesNotMatch(nav, /Score Entry/);
  assert.doesNotMatch(guide, /entering attendance or scores/);
});

test("personal comment editors ask for text and one performance range", () => {
  const admin = readSource(
    "features",
    "academic-admin",
    "CommentTemplatesWorkspace.jsx",
  );
  const teacher = readSource(
    "pages",
    "teacher",
    "TeacherCommentTemplatesPage.jsx",
  );

  for (const source of [admin, teacher]) {
    assert.doesNotMatch(source, /Template name/);
    assert.match(source, /minimum_score/);
    assert.match(source, /maximum_score/);
    assert.match(source, /is_default/);
    assert.match(source, /New range comment/);
    assert.match(source, /Make default/);
    assert.match(source, /default for this exact range/i);
  }
});

test("teacher student-comment picker is scoped to calculated performance", () => {
  const source = readSource(
    "pages",
    "teacher",
    "TeacherStudentCommentsPage.jsx",
  );

  assert.match(source, /listTeacherTemplates/);
  assert.doesNotMatch(source, /overall_grade|Overall grade/);
  assert.match(source, /minimum_score/);
  assert.match(source, /maximum_score/);
  assert.match(source, /Default suggestion/);
  assert.match(source, /editor\.row\.average/);
  assert.doesNotMatch(source, /suggested_template\.name/);
});

test("teacher comment editor is read-only until academic results are ready", () => {
  const source = readSource(
    "pages",
    "teacher",
    "TeacherStudentCommentsPage.jsx",
  );

  assert.match(source, /disabled=\{!editor\.row\.academic_ready\}/);
  assert.match(source, /older draft is preserved for review but remains read-only/);
  assert.match(source, /!editor\.row\.academic_ready/);
  assert.match(source, /finalized and locked/);
});

test("reassignment requires configuration, preview and reason in order", () => {
  const directory = readSource("pages", "admin", "StudentDirectoryPage.jsx");
  const modal = readSource("components", "ui", "Modal.jsx");
  assert.match(directory, /step: "configure"/);
  assert.match(directory, /preview, step: "preview", previewLoading: false/);
  assert.match(directory, /moveReassignmentStep\("preview", "reason"\)/);
  assert.match(directory, /reassignmentStep === "reason" \? "preview" : "configure"/);
  assert.match(directory, /placementState\?\.step !== "reason" \|\| !placementState\.preview/);
  assert.match(directory, /form="reassignment-reason"/);
  assert.match(directory, /onChange=\{\(event\) => updateReassignmentReason\(event\.target\.value\)\}/);
  assert.match(directory, /carry_finalized_results: Boolean\(placementState\.carryFinalizedResults\)/);
  assert.match(modal, /backdrop-blur-sm/);
});

test("teacher Broadsheet keeps subjects in View Result, not in the student roster", () => {
  const roster = readSource("pages", "teacher", "TeacherStudentCommentsPage.jsx");
  const result = readSource("pages", "teacher", "TeacherBroadsheetResultPage.jsx");
  assert.doesNotMatch(roster, /subjectColumns|subject_name|curriculum_subject_id|Loading subject marks/);
  assert.match(roster, /<BroadsheetResultDrawer/);
  assert.match(roster, /student_photo_urls/);
  assert.match(roster, /onClick=\{\(\) => openEditor\(row\)\}/);
  assert.match(result, /getTeacherBroadsheetStudent/);
  assert.match(result, /result\.results/);
});

test("admin can open and withdraw an override without a teacher-comment status gate", () => {
  const broadsheet = readSource("pages", "admin", "AdminStudentBroadsheetPage.jsx");
  const modal = readSource("features", "academic-admin", "TeacherCommentOverrideModal.jsx");
  const audit = readSource("features", "academic-admin", "TeacherCommentOverrideAuditWorkspace.jsx");
  assert.match(broadsheet, /\]\s*:\s*\[\]\),\s*\{\s*label: "Override comment"/u);
  assert.match(broadsheet, /getActiveTeacherCommentOverride/);
  assert.match(broadsheet, /withdrawTeacherCommentOverride\(override\.active\.id\)/u);
  assert.match(modal, /aria-label="Withdraw override"/);
  assert.match(modal, /confirmWithdrawal/);
  assert.match(audit, /item\.withdrawn_at[^\n]+Withdrawn/u);
});

test("admin Broadsheet shows a personal comment badge only when the server marks the row", () => {
  const broadsheet = readSource("pages", "admin", "AdminStudentBroadsheetPage.jsx");
  assert.match(broadsheet, /row\.admin_commented \? <Badge variant="info">You commented<\/Badge> : null/u);
});
