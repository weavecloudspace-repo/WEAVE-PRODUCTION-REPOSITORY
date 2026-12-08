import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readPage = (name) => readFile(new URL(`../../src/pages/${name}`, import.meta.url), "utf8");

test("invitation pages render their shared title only in the dashboard shell", async () => {
  const source = await readPage("admin/AdminInvitationPage.jsx");
  assert.match(source, /<DashboardLayout\b[^>]*\btitle=\{config\.title\}/);
  assert.doesNotMatch(source, /<h[12][^>]*>\s*\{config\.title\}/);
});

test("comment templates have one page heading, owned by the page", async () => {
  const source = await readPage("teacher/TeacherCommentTemplatesPage.jsx");
  assert.match(source, /<DashboardLayout role="teacher">/);
  assert.doesNotMatch(source, /<DashboardLayout\b[^>]*\btitle=/);
  assert.match(source, /<h1[^>]*>\s*My Comment Templates\s*<\/h1>/);
});

test("term plan shows a second heading only for a specific term", async () => {
  const source = await readPage("admin/SubscriptionOptionsPage.jsx");
  assert.match(source, /<DashboardLayout\b[^>]*\btitle="Term Plan"/);
  assert.match(source, /\{term \? \(\s*<h2[^>]*>\{termLabel\(term\)\}<\/h2>\s*\) : null\}/);
  assert.doesNotMatch(source, /termLabel\(term\)\s*:\s*"Term plan"/);
});
