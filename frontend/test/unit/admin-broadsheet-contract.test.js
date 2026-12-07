import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = (path) => readFile(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("admin Broadsheet opens as a dedicated protected page and past readiness links redirect", async () => {
  const [nav, routes, results, legacy] = await Promise.all([
    source("components/layout/navConfig.js"),
    source("routes/adminRoutes.jsx"),
    source("features/academic-admin/academicWorkflowConfig.js"),
    source("pages/admin/AcademicWorkflowPage.jsx"),
  ]);
  assert.match(nav, /label: "Broadsheet", to: "\/admin\/academic\/results\/broadsheet".*tourTarget: false/);
  assert.match(routes, /results\/broadsheet" element=\{protectedWorkflow\(<AdminStudentBroadsheetPage/);
  assert.match(results, /label: "Student Broadsheet", to: "\/admin\/academic\/results\/broadsheet"/);
  assert.match(legacy, /"ready"\)[\s\S]*?<Navigate to=\{`\/admin\/academic\/results\/broadsheet/);
});

test("both roles share the result drawer, but keep their separate result and passport routes", async () => {
  const [admin, teacher, detail, portraits, modal] = await Promise.all([
    source("pages/admin/AdminStudentBroadsheetPage.jsx"),
    source("pages/teacher/TeacherStudentCommentsPage.jsx"),
    source("pages/teacher/TeacherBroadsheetResultPage.jsx"),
    source("pages/teacher/BroadsheetStudentPortrait.jsx"),
    source("components/ui/Modal.jsx"),
  ]);
  assert.match(admin, /<BroadsheetResultDrawer role="admin"/);
  assert.match(admin, /passport_photo_url/);
  assert.match(teacher, /<BroadsheetResultDrawer\s+role="teacher"/);
  assert.match(teacher, /openEditor\(row\)/);
  assert.match(detail, /placement="right"/);
  assert.match(detail, /getAdminBroadsheetStudent[\s\S]*?getTeacherBroadsheetStudent/);
  assert.match(portraits, /getAdminBroadsheetPassports/);
  assert.match(portraits, /getTeacherBroadsheetPassports/);
  assert.match(modal, /items-stretch justify-end/);
  assert.match(modal, /role="dialog"/);
});
