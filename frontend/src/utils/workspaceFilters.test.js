import assert from "node:assert/strict";
import test from "node:test";
import {
  readFilterScope,
  readWorkspaceFilters,
  replaceFilterScope,
  restoreSelection,
  saveWorkspaceFilters,
  workspaceFilterKey,
} from "./workspaceFilters.js";

const actor = { sub: "teacher", tenant_id: "school", role: "teacher", sid: "session" };
const page = "teacher-results";

function tabStorage() {
  const memory = new Map();
  return () => ({ getItem: (key) => memory.get(key), setItem: (key, value) => memory.set(key, value) });
}

test("fresh route reads the filters in the same authenticated tab", () => {
  const storage = tabStorage();
  const key = workspaceFilterKey(page, actor);
  saveWorkspaceFilters(storage, key, { assignmentId: "assignment-2", search: "Test student" });
  saveWorkspaceFilters(storage, key, { search: "" });
  assert.deepEqual(readWorkspaceFilters(storage, workspaceFilterKey(page, actor)), {
    assignmentId: "assignment-2", search: "",
  });
  assert.deepEqual(readWorkspaceFilters(tabStorage(), key), {});
});

test("the route, school, login session and actor do not share filters", () => {
  const storage = tabStorage();
  saveWorkspaceFilters(storage, workspaceFilterKey(page, actor), { search: "Test student" });
  for (const change of [{ sub: "other" }, { tenant_id: "other" }, { role: "admin" }, { sid: "new" }, { sid: null }]) {
    assert.deepEqual(readWorkspaceFilters(storage, workspaceFilterKey(page, { ...actor, ...change })), {});
  }
  assert.deepEqual(readWorkspaceFilters(storage, workspaceFilterKey("teacher-students", actor)), {});
});

test("unavailable storage, invalid or expired snapshots, and unsaved selection are safe", () => {
  const storage = tabStorage();
  const blocked = () => { throw new Error("storage disabled"); };
  const key = workspaceFilterKey(page, actor);
  assert.doesNotThrow(() => saveWorkspaceFilters(blocked, key, { search: "x" }));
  assert.deepEqual(readWorkspaceFilters(blocked, key), {});
  storage().setItem(key, "not-json");
  assert.deepEqual(readWorkspaceFilters(storage, key), {});
  saveWorkspaceFilters(storage, key, { search: "x" }, 1);
  assert.deepEqual(readWorkspaceFilters(storage, key, 24 * 60 * 60 * 1000), {});
  assert.equal(restoreSelection([{ id: "first" }, { id: "second" }], "second"), "second");
  assert.equal(restoreSelection([{ id: "first" }], "revoked"), "first");
  assert.equal(restoreSelection([], "revoked"), undefined);
});

test("explicit links take precedence without carrying another class's search", () => {
  const fields = ["class_id", "term_id"];
  const saved = { class_id: "old", term_id: "old-term", search: "Test student" };
  assert.deepEqual(readFilterScope(new URLSearchParams("class_id=new"), saved, fields), { class_id: "new" });
  assert.deepEqual(readFilterScope(new URLSearchParams("class_id=old"), saved, fields), saved);
  const calls = [];
  const update = (...args) => calls.push(args);
  replaceFilterScope(new URLSearchParams("view=overview"), update, fields, { class_id: "new" });
  assert.equal(calls.length, 0);
  replaceFilterScope(new URLSearchParams("view=overview&class_id=old&search=12345"), update, fields,
    { class_id: "new", search: "Student 2" }, { removeSearch: true });
  assert.equal(calls[0][0].toString(), "view=overview&class_id=new");
  assert.deepEqual(calls[0][1], { replace: true, preventScrollReset: true });
});
