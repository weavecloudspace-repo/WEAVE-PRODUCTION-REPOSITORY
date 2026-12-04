export function reportCardPreviewParams(current, cardId, childId = null) {
  const next = new URLSearchParams(current);
  if (cardId) next.set("preview", cardId);
  else next.delete("preview");
  if (cardId && childId) next.set("preview_child", childId);
  else next.delete("preview_child");
  return next;
}
