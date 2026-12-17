import { activeCommentTemplatesForScore } from "../../utils/scoreRanges.js";

export function teacherCommentChoices(templates, average) {
  return activeCommentTemplatesForScore(templates, average)
    .sort((left, right) => Number(right.is_default) - Number(left.is_default));
}

export function openTeacherComment(row, templates) {
  const { comment, suggested_template: suggestion } = row;
  const sourceId = comment?.source_template_id;
  const text = comment?.comment_text ?? "";
  const editor = { row, mode: "manual", text, templateId: "" };
  if (!row.academic_ready) return editor;
  if (!comment) return suggestion ? { ...editor, mode: "default" } : editor;

  // A prior edit may still carry a template ID. Never replace the teacher's wording.
  if (!sourceId) return editor;
  if (suggestion?.id === sourceId && suggestion.text === text) return { ...editor, mode: "default" };
  const previous = teacherCommentChoices(templates, row.average).find((item) => item.id === sourceId);
  if (previous?.text === text) return { ...editor, mode: "template", templateId: sourceId };
  return editor;
}

export function teacherCommentSelection(editor, choices) {
  if (!editor?.row.academic_ready) return null;
  if (editor.mode === "manual") {
    const text = editor.text.trim();
    return text ? { comment_text: text, source_template_id: null } : null;
  }
  const template = editor.mode === "default"
    ? editor.row.suggested_template
    : choices.find((item) => item.id === editor.templateId);
  return template ? { comment_text: template.text, source_template_id: template.id } : null;
}
