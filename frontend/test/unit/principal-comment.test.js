import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import {
  commentDraft, draftCommentUpdate, selectedCommentTemplate,
} from "../../src/features/academic-admin/principalComment.js";
import { activeCommentTemplatesForScore } from "../../src/utils/scoreRanges.js";

const low = { id: "low", status: "active", minimum_score: 0, maximum_score: 49, is_default: true, text: "Keep practising." };
const other = { ...low, id: "other", is_default: false, text: "Review your notes." };
const high = { ...low, id: "high", minimum_score: 50, maximum_score: 100, text: "Well done." };
const matches = (score) => activeCommentTemplatesForScore([low, other, high], score);

test("a new student's default preview follows the same decimal boundaries as saved choices", () => {
  for (const [score, expected] of [[0, low], ["49.81", low], ["50.00", high], [null, null]]) {
    assert.equal(selectedCommentTemplate(commentDraft(), matches(score)), expected);
  }
  assert.equal(draftCommentUpdate(commentDraft(), [other]), null);
  assert.equal(draftCommentUpdate(commentDraft(), [low, { ...other, is_default: true }]), null);
});

test("only the current source is submitted even with a retained manual draft and saved choice", () => {
  const draft = commentDraft({ principal_comment: "  Personal feedback  " });
  assert.equal(draft.mode, "manual");
  const saved = { ...draft, mode: "template", templateId: other.id };
  assert.deepEqual(draftCommentUpdate(saved, matches(45)), {
    principal_comment: other.text, principal_template_id: other.id,
  });
  assert.deepEqual(draftCommentUpdate({ ...saved, mode: "default" }, matches(45)), {
    principal_comment: low.text, principal_template_id: low.id,
  });
  assert.deepEqual(draftCommentUpdate({ ...saved, mode: "manual" }, []), {
    principal_comment: "Personal feedback", principal_template_id: null,
  });
  assert.equal(draftCommentUpdate({ ...draft, comment: "  " }, matches(45)), null);
  assert.deepEqual(commentDraft(), { mode: "default", templateId: "", comment: "" });
});

test("an unavailable saved template cannot silently become a manual or default update", () => {
  const saved = commentDraft({ principal_comment: other.text, principal_comment_source_template_id: other.id });
  assert.equal(saved.mode, "template");
  assert.equal(saved.comment, other.text);
  assert.equal(draftCommentUpdate(saved, matches(50)), null);
  assert.equal(draftCommentUpdate(saved, [low]), null);
});

test("creation and editing share the source picker, with mobile actions after the fields", async () => {
  const source = await readFile(new URL("../../src/features/academic-admin/ReportCardsWorkspace.jsx", import.meta.url), "utf8");
  assert.equal(source.match(/<PrincipalCommentFields/g)?.length, 2);
  assert.match(source, /onChange=\{\(\) => onChange\(\{ mode \}\)\}/);
  assert.match(source, /<PrincipalCommentFields\s+draft=\{generationDraft\}[\s\S]*?Create & Exit[\s\S]*?Create & Add More/);
  assert.match(source, /setSelectedStudent\(student\);\s*setGenerationDraft\(commentDraft\(\)\)/);
  assert.doesNotMatch(source, /may use only saved wording/);
});
