export function displayTeacherCommentStatus(row) {
  if (row?.has_admin_override) return "admin_override";
  return ["draft", "submitted", "needs_review"].includes(row?.comment_status)
    ? row.comment_status
    : "not_started";
}

export function filterStudentCommentRows(rows = [], search = "", status = "all") {
  const query = String(search || "").trim().toLocaleLowerCase();
  if (!query && status === "all") return rows;
  return rows.filter((row) => {
    const commentStatus = displayTeacherCommentStatus(row);
    const statusMatches = status === "all" || commentStatus === status ||
      (status === "needs_attention" && ["not_started", "draft", "needs_review"].includes(commentStatus));
    return statusMatches &&
      (!query || [row?.student_name, row?.admission_number].some((value) =>
        String(value || "").toLocaleLowerCase().includes(query),
      ));
  });
}
