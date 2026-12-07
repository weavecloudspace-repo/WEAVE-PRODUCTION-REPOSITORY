import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";

const studentLabel = (student) => [student?.student_name || "Student", student?.admission_number].filter(Boolean).join(" · ");
const humanize = (value) => String(value || "Not set").replaceAll("_", " ");

export default function TeacherCommentOverrideModal({ state, saving, onChange, onClose, onSubmit }) {
  return (
    <Modal
      open={Boolean(state)}
      title="Override class-teacher comment"
      description="Use this only when the effective class-teacher comment is missing or needs review. The reason is stored as audit evidence."
      onClose={saving ? undefined : onClose}
    >
      {state ? (
        <form className="space-y-4" onSubmit={onSubmit}>
          <div className="rounded-xl border border-warning/30 bg-warning-soft/40 px-4 py-3 text-sm text-text-soft">
            <p className="font-semibold text-text">{studentLabel(state.student)}</p>
            <p className="mt-1">Current teacher-comment state: {humanize(state.student.teacher_comment_status)}</p>
          </div>
          <label className="grid gap-1.5 text-sm font-medium text-text-soft">Override comment<textarea value={state.comment_text} onChange={(event) => onChange((current) => ({ ...current, comment_text: event.target.value }))} rows={5} maxLength={2000} className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-sm text-text outline-none focus:border-primary" required /></label>
          <label className="grid gap-1.5 text-sm font-medium text-text-soft">Audit reason<textarea value={state.reason} onChange={(event) => onChange((current) => ({ ...current, reason: event.target.value }))} rows={3} maxLength={1000} className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-sm text-text outline-none focus:border-primary" required /></label>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" disabled={saving} onClick={onClose}>Cancel</Button><Button type="submit" disabled={saving}>{saving ? "Saving..." : "Record override"}</Button></div>
        </form>
      ) : null}
    </Modal>
  );
}
