import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { positionFloatingMenu } from "../../src/components/ui/floatingMenuPosition.js";
import {
  reportCardActionOptions,
  reportCardDisplayStatus,
  reportCardMenuFocusIndex,
} from "../../src/features/academic-admin/reportCardActionOptions.js";

const labels = (status, flags) => reportCardActionOptions(status, flags).map(({ label }) => label);

test("report row menu preserves the existing draft, outdated, and published controls", () => {
  assert.deepEqual(labels("draft"), ["Preview", "Edit comment", "Publish", "Regenerate draft"]);
  assert.deepEqual(labels("draft", { outdated: true }), ["Preview", "Edit comment", "Regenerate draft"]);
  assert.deepEqual(labels("published"), ["Preview", "Create editable revision"]);
  assert.deepEqual(labels("published", { hasRevisionDraft: true }), ["Preview"]);
  assert.deepEqual(labels("withdrawn"), ["Preview"]);
  assert.deepEqual(reportCardActionOptions("draft", { busy: true }).filter(({ disabled }) => disabled).map(({ key }) => key), ["publish", "revise"]);
});

test("arrow navigation wraps between available actions", () => {
  assert.equal(reportCardMenuFocusIndex("ArrowDown", -1, 4), 0);
  assert.equal(reportCardMenuFocusIndex("ArrowDown", 3, 4), 0);
  assert.equal(reportCardMenuFocusIndex("ArrowUp", 0, 4), 3);
  assert.equal(reportCardMenuFocusIndex("Home", 2, 4), 0);
  assert.equal(reportCardMenuFocusIndex("End", 2, 4), 3);
  assert.equal(reportCardMenuFocusIndex("Escape", 2, 4), null);
  assert.equal(reportCardMenuFocusIndex("ArrowDown", -1, 0), null);
});

test("portaled report actions fit below the first row, above the last, and inside a narrow viewport", () => {
  const viewport = { left: 0, top: 0, width: 230, height: 470 };
  const menu = { width: 224, height: 192 };
  const first = positionFloatingMenu({ left: 185, right: 221, top: 60, bottom: 96 }, menu, viewport, { align: "right" });
  const last = positionFloatingMenu({ left: 185, right: 221, top: 419, bottom: 455 }, menu, viewport, { align: "right" });
  assert.equal(first.top, 104);
  assert.equal(last.top, 219);
  for (const position of [first, last]) {
    assert.equal(position.left, 8);
    assert.equal(position.left + position.width, 222);
    assert.ok(position.maxHeight >= menu.height);
  }
});

test("the admin list keeps its visible status and calls existing lifecycle handlers", async () => {
  const read = (path) => readFile(new URL(path, import.meta.url), "utf8");
  const [workspace, menu, dropdown] = await Promise.all([
    read("../../src/features/academic-admin/ReportCardsWorkspace.jsx"),
    read("../../src/features/academic-admin/ReportCardActionMenu.jsx"),
    read("../../src/components/ui/Dropdown.jsx"),
  ]);
  assert.match(workspace, /renderStatus=\{reportCardDisplayStatus\}/);
  assert.match(workspace, /renderActions=\{rowActions\}/);
  assert.match(workspace, /onPublish=\{\(\) => publish\(card\)\}/);
  assert.match(workspace, /onRevise=\{\(\) => \{ if \(canActOnReport\(card, "revise"\)\) setRevisionTarget\(card\)/);
  assert.match(workspace, /disabled=\{!canActOnReport\(revisionTarget, "revise"\)\}/);
  assert.match(workspace, /await refreshLifecycleConflict\(requestError\)/);
  assert.match(menu, /<Dropdown[\s\S]*strategy="fixed"/);
  assert.match(menu, /aria-haspopup="menu"/);
  assert.match(menu, /role="menuitem"/);
  assert.match(menu, /event\.key === "Escape"/);
  assert.match(dropdown, /createPortal\(menu, host\)/);
});

test("superseded snapshots are read-only regardless of previous status", () => {
  for (const status of ["published", "draft", "archived"]) {
    assert.deepEqual(labels(status, { outdated: true, superseded: true }), ["Preview"]);
    assert.equal(reportCardDisplayStatus({ status, is_outdated: true, superseded_at: "2026-12-09T10:00:00Z" }), "superseded");
  }
  assert.equal(reportCardDisplayStatus({ status: "published", is_outdated: true }), "outdated");
  assert.deepEqual(labels("published", { outdated: true }), ["Preview", "Create editable revision"]);
  assert.equal(reportCardDisplayStatus({ status: "archived", is_outdated: true }), "archived");
  assert.deepEqual(labels("archived"), ["Preview"]);
});

test("record state filters are sent to the server and distinguish all three states", async () => {
  const workspace = await readFile(new URL("../../src/features/academic-admin/ReportCardsWorkspace.jsx", import.meta.url), "utf8");
  assert.match(workspace, /record_state: filters.record_state \|\| undefined/);
  for (const state of ["current", "outdated", "superseded"]) {
    assert.match(workspace, new RegExp('value: "' + state + '"'));
  }
  assert.doesNotMatch(workspace, /is_outdated:\s*filters.record_state/);
});
