// Keep both inputs local to one report. Only the active source may be submitted.
export function commentDraft(card) {
  const templateId = card?.principal_comment_source_template_id || "";
  const comment = card?.principal_comment || "";
  return {
    mode: templateId ? "template" : comment ? "manual" : "default",
    templateId,
    comment,
  };
}

export function selectedCommentTemplate(draft, matches) {
  if (draft.mode === "manual") return null;
  if (draft.mode === "template") return matches.find((item) => item.id === draft.templateId) ?? null;
  const defaults = matches.filter((item) => item.is_default);
  return defaults.length === 1 ? defaults[0] : null;
}

export function draftCommentUpdate(draft, matches) {
  const template = selectedCommentTemplate(draft, matches);
  const text = draft.mode === "manual" ? draft.comment.trim() : template?.text;
  if (!text) return null;
  return { principal_comment: text, principal_template_id: template?.id ?? null };
}
