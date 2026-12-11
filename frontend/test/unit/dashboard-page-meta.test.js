import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  getDashboardPageMeta,
  registerDashboardPageMeta,
} from "../../src/components/layout/dashboardPageMeta.js";

const dashboard = JSON.stringify(["/student/dashboard", "student", true]);
const subjects = JSON.stringify(["/student/subjects", "student", true]);
const password = JSON.stringify(["/student/change-password", "student", false]);

test("first login child registration retains the student portal heading", () => {
  const meta = { title: "Ayimora's Portal" };
  const registered = registerDashboardPageMeta(null, dashboard, meta, "student", true);
  assert.equal(getDashboardPageMeta(registered, dashboard, "student", true).title, meta.title);
  assert.equal(registerDashboardPageMeta(registered, dashboard, meta, "student", true), registered);
});

test("route transitions do not show a previous page's title or actions", () => {
  const registered = registerDashboardPageMeta(null, dashboard, {
    title: "Student portal",
    actions: {},
    description: "Student overview",
  }, "student", true);
  assert.deepEqual(getDashboardPageMeta(registered, subjects, "student", true), {
    role: "student", title: null, description: null, actions: null, onboardingModalEnabled: true,
  });
  const next = registerDashboardPageMeta(registered, subjects, { title: "Subjects" }, "student", true);
  assert.equal(getDashboardPageMeta(next, subjects, "student", true).title, "Subjects");
  assert.equal(getDashboardPageMeta(next, password, "student", false).onboardingModalEnabled, false);
});

test("shell derives the header from active route registration without a competing reset effect", async () => {
  const source = await readFile(new URL("../../src/components/layout/DashboardLayout.jsx", import.meta.url), "utf8");
  const shell = source.slice(source.indexOf("export function DashboardShell("), source.indexOf("function DashboardLayout("));
  assert.match(shell, /getDashboardPageMeta\(/);
  assert.match(shell, /registerDashboardPageMeta\(/);
  assert.doesNotMatch(shell, /useEffect\(/);
});
