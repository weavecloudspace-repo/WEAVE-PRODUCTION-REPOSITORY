import assert from "node:assert/strict";
import test from "node:test";
import {
  openTeacherComment, teacherCommentChoices, teacherCommentSelection,
} from "../../src/features/report-comments/teacherCommentEditor.js";

const suggestion = { id: "default", status: "active", minimum_score: 40, maximum_score: 49, is_default: true, text: "Practise daily." };
const alternate = { ...suggestion, id: "alternate", is_default: false, text: "Review your notes." };
const high = { ...suggestion, id: "high", minimum_score: 50, maximum_score: 100, text: "Well done." };
const templates = [alternate, high, suggestion, { ...alternate, id: "old", status: "archived" }];
const row = { academic_ready: true, average: "49.81", suggested_template: suggestion };
const choices = teacherCommentChoices(templates, row.average);

test("the class teacher sees only active choices for this score and starts with the server suggestion", () => {
  assert.deepEqual(choices, [suggestion, alternate]);
  assert.deepEqual(teacherCommentChoices(templates, "50.00"), [high]);
  const editor = openTeacherComment(row, templates);
  assert.equal(editor.mode, "default");
  assert.deepEqual(teacherCommentSelection(editor, choices), {
    comment_text: suggestion.text, source_template_id: suggestion.id,
  });
});

test("switching sources submits only the selected wording and restores manual text without an ID", () => {
  const editor = { ...openTeacherComment(row, templates), text: "  Original work  ", templateId: alternate.id };
  const select = (mode) => teacherCommentSelection({ ...editor, mode }, choices);
  assert.deepEqual(select("template"), { comment_text: alternate.text, source_template_id: alternate.id });
  assert.deepEqual(select("default"), { comment_text: suggestion.text, source_template_id: suggestion.id });
  assert.deepEqual(select("manual"), { comment_text: "Original work", source_template_id: null });
  assert.equal(openTeacherComment(row, templates).text, "");
});

test("reopening a draft respects its wording even if an old template reference survives", () => {
  const reopen = (source_template_id, comment_text) => openTeacherComment({
    ...row, comment: { source_template_id, comment_text },
  }, templates);
  assert.equal(reopen(suggestion.id, suggestion.text).mode, "default");
  const saved = reopen(alternate.id, alternate.text);
  assert.equal(saved.mode, "template");
  assert.equal(saved.templateId, alternate.id);
  for (const [id, text] of [[null, suggestion.text], [suggestion.id, "Personal edit"], ["old", alternate.text], [high.id, high.text]]) {
    const editor = reopen(id, text);
    assert.equal(editor.mode, "manual");
    assert.deepEqual(teacherCommentSelection(editor, choices), { comment_text: text, source_template_id: null });
  }
});

test("read-only, blank, missing and out-of-range selections cannot be saved or submitted", () => {
  const editor = openTeacherComment({ ...row, suggested_template: null }, []);
  assert.equal(editor.mode, "manual");
  assert.equal(teacherCommentSelection({ ...editor, text: " " }, []), null);
  assert.equal(teacherCommentSelection({ ...editor, mode: "default" }, []), null);
  assert.equal(teacherCommentSelection({ ...editor, mode: "template", templateId: high.id }, choices), null);
  const locked = openTeacherComment({ ...row, academic_ready: false, comment: { comment_text: "Keep me" } }, templates);
  assert.equal(locked.text, "Keep me");
  assert.equal(teacherCommentSelection(locked, choices), null);
});
