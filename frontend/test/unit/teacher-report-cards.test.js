import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { tourContentForItem } from "../../src/features/guides/workspaceTourContent.js";

const read = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("teacher report cards are behind the class-duty route and navigation guard", () => {
  assert.match(read("components/layout/navConfig.js"), /label: "Report Cards",\s+to: "\/teacher\/report-cards",\s+icon: FileText,\s+requiresClassTeacher: true/);
  const routes = read("routes/teacherRoutes.jsx");
  const dutyStart = routes.indexOf("<Route element={<TeacherClassDutyRoute />}>");
  assert.ok(dutyStart >= 0);
  assert.match(routes.slice(dutyStart, routes.indexOf("</Route>", dutyStart)), /path="\/teacher\/report-cards"/);
  assert.match(read("features/guides/workspaceTourState.js"), /TEACHER_CLASS_DUTY_ROUTES = \[[^\]]*"\/teacher\/report-cards"/);
});

test("the teacher tour explains previews without advertising printing", () => {
  const entry = tourContentForItem("teacher", { to: "/teacher/report-cards", label: "Report Cards" }, { dedicated: true, dedicatedKind: "class-duties" });
  assert.match(entry.description, /assigned classes/);
  assert.match(entry.description, /class, session, or term/);
  assert.match(entry.description, /read-only preview/);
  assert.equal(entry.preview.includes("Print a report"), false);
});

test("teacher previews select the role-scoped loader and hide export actions", () => {
  assert.match(read("components/shared/useReportCardPreview.js"), /teacher: \(\) => reportCardService\.getTeacherReportCard/);
  assert.match(read("components/shared/ReportCardDocumentActions.jsx"), /if \(role === "teacher"\) return null/);
  const page = read("pages/teacher/TeacherReportCardsPage.jsx");
  assert.match(page, /<ReportCardPreview role="teacher"/);
  assert.doesNotMatch(page, /publishReportCard|regenerateReportCard|updatePrincipalComment/);
});
