import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { reportReadinessConflicts, teacherReadinessConflicts } from "./reportReadinessConflicts.js";

const commentCopy = {
  missing: ["Missing", "No class-teacher comment is on file for this report."],
  needs_review: ["Needs review", "The class-teacher comment needs to be reviewed and submitted for the current results."],
  required: ["Required", "A current class-teacher comment is required before this report can be generated."],
};

export default function StudentReadinessConflictsModal({ row, onClose, mode = "report" }) {
  const conflicts = mode === "teacher" ? teacherReadinessConflicts(row) : reportReadinessConflicts(row);
  const student = [row?.student_name || "Student", row?.admission_number].filter(Boolean).join(" · ");
  const comment = conflicts?.teacherComment ? commentCopy[conflicts.teacherComment] : null;
  const results = conflicts?.results;
  return (
    <Modal
      open={Boolean(conflicts)}
      title="Readiness conflicts"
      description={student}
      onClose={onClose}
      className="max-w-xl"
      footer={<div className="flex justify-end"><Button type="button" onClick={onClose}>Close</Button></div>}
    >
      <div className="space-y-3">
        {results && (
          <section className="min-w-0 rounded-xl border border-border">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
              <h3 className="text-sm font-semibold text-text">Locked results</h3>
              <Badge variant="warning">{results.locked}/{results.expected} locked</Badge>
            </div>
            <div className="px-4 py-3 text-sm text-text-soft">
              {results.subjects.length ? (
                <>
                  <p>These subjects do not have locked results for this period:</p>
                  <ul className="mt-2 grid list-disc gap-x-5 gap-y-1 pl-5 sm:grid-cols-2">
                    {results.subjects.map((subject, index) => (
                      <li key={`${subject}-${index}`} className="break-words">{subject}</li>
                    ))}
                  </ul>
                </>
              ) : (
                <p>{results.expected === 0
                  ? "No expected subjects were found for this period. Check this student’s enrollment and curriculum."
                  : conflicts.performanceUnavailable
                    ? "The expected results are locked, but Weave couldn’t calculate the weighted overall percentage. Ask an administrator to check the finalized assessment components for this period."
                    : "Some expected results are not locked. Check the Results workspace for this period."}</p>
              )}
            </div>
          </section>
        )}
        {comment && (
          <section className="rounded-xl border border-border">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
              <h3 className="text-sm font-semibold text-text">Class-teacher comment</h3>
              <Badge variant="warning">{comment[0]}</Badge>
            </div>
            <div className="space-y-2 px-4 py-3 text-sm text-text-soft">
              <p>{comment[1]}</p>
              {results && <p className="text-text-muted">Locking the results is still required, even if the comment is overridden.</p>}
            </div>
          </section>
        )}
        {!results && !comment && (
          <p className="rounded-xl border border-border px-4 py-3 text-sm text-text-soft">
            This report isn’t ready. Refresh readiness to see any updated details for this student.
          </p>
        )}
      </div>
    </Modal>
  );
}
