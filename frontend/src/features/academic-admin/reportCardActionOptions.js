export function reportCardActionOptions(status, { outdated, hasRevisionDraft, busy } = {}) {
  const options = [{ key: "preview", label: "Preview" }];
  if (status === "draft") {
    options.push({ key: "editComment", label: "Edit comment" });
    if (!outdated) options.push({ key: "publish", label: "Publish", disabled: busy });
    options.push({ key: "revise", label: "Regenerate draft", disabled: busy });
  } else if (status === "published" && !hasRevisionDraft) {
    options.push({ key: "revise", label: "Create editable revision", disabled: busy });
  }
  return options;
}

export function reportCardMenuFocusIndex(key, current, count) {
  if (count === 0) return null;
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  if (key === "ArrowDown") return (current + 1) % count;
  if (key === "ArrowUp") return current < 0 ? count - 1 : (current + count - 1) % count;
  return null;
}
