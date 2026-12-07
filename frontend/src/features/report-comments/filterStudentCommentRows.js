export function filterStudentCommentRows(rows = [], search = "", status = "all") {
  const query = String(search || "").trim().toLocaleLowerCase();
  if (!query && status === "all") return rows;
  return rows.filter((row) =>
    (status === "all" || row?.comment_status === status) &&
    (!query || [row?.student_name, row?.admission_number].some((value) =>
      String(value || "").toLocaleLowerCase().includes(query),
    )),
  );
}
