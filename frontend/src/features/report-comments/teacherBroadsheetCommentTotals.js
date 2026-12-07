// Same status and readiness rules as the teacher dashboard's comment summary.
export function teacherBroadsheetCommentTotals(rows) {
  let requiring = 0;
  let drafts = 0;
  let submitted = 0;
  let needsReview = 0;
  let ready = 0;
  for (const row of rows) {
    const status = row.comment_status;
    if (row.academic_ready) {
      ready += 1;
      if (status !== "submitted") requiring += 1;
    }
    if (status === "draft") drafts += 1;
    if (status === "submitted") submitted += 1;
    if (status === "needs_review") needsReview += 1;
  }

  // Keep Decimal.quantize's half-even rounding without floating-point ties.
  const scaled = submitted * 10_000;
  let hundredths = ready ? Math.floor(scaled / ready) : 0;
  const remainder = ready ? (scaled % ready) * 2 : 0;
  if (ready && (remainder > ready || (remainder === ready && hundredths % 2))) {
    hundredths += 1;
  }
  return {
    students_requiring_comments: requiring,
    draft_comments: drafts,
    submitted_comments: submitted,
    needs_review_comments: needsReview,
    comment_completion_percent: (hundredths / 100).toFixed(2),
  };
}
