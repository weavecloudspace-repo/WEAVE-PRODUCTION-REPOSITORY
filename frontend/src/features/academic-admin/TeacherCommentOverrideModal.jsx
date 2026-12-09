import { Trash2 } from "lucide-react";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";

const studentLabel = (student) => [student?.student_name || "Student", student?.admission_number].filter(Boolean).join(" · ");
const humanize = (value) => String(value || "Not set").replaceAll("_", " ");

export default function TeacherCommentOverrideModal({ state, saving, onChange, onClose, onSubmit, onWithdraw }) {
  return (
    <Modal
      open={Boolean(state)}
      title="Override class-teacher comment"
      description="An override takes priority over a teacher’s submission on the next report card. Changes are recorded in the audit history."
      onClose={saving ? undefined : onClose}
    >
      {state ? (
        <form className="space-y-4" onSubmit={onSubmit}>
          <div className="rounded-xl border border-warning/30 bg-warning-soft/40 px-4 py-3 text-sm text-text-soft">
            <p className="font-semibold text-text">{studentLabel(state.student)}</p>
            <p className="mt-1">Current teacher-comment state: {humanize(state.student.teacher_comment_status)}</p>
          </div>
          {state.loading ? <p role="status" className="text-sm text-text-muted">Checking for an active override…</p> : null}
          {state.loadError ? <p role="alert" className="text-sm text-error">{state.loadError}</p> : null}
          {state.conflict ? <p role="status" className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm text-text">
            The active override changed while you were editing. Your entries are preserved. Copy anything you want to keep, then close and reopen before saving.
          </p> : null}
          {state.active ? (
            <div className="rounded-xl border border-border bg-surface-muted/40 px-4 py-3">
              <div className="flex items-center justify-between gap-3">
                <p className="text-sm font-semibold text-text">Current override</p>
                <Button type="button" size="icon" variant="outline" disabled={saving || state.conflict || state.confirmWithdrawal}
                  aria-label="Withdraw override" title="Withdraw override"
                  onClick={() => onChange((current) => ({ ...current, confirmWithdrawal: true }))}>
                  <Trash2 className="h-4 w-4 text-error" aria-hidden="true" />
                </Button>
              </div>
              <p className="mt-2 whitespace-pre-wrap break-words text-sm text-text-soft">{state.active.comment_text}</p>
            </div>
          ) : null}
          {state.confirmWithdrawal ? (
            <div className="space-y-3 rounded-xl border border-warning/30 bg-warning-soft/40 p-4">
              <p className="text-sm text-text-soft">Withdraw this override? The next report card will use the teacher’s valid submitted comment if one exists. The audit history and published cards are kept.</p>
              <div className="flex flex-wrap justify-end gap-2">
                <Button type="button" variant="outline" disabled={saving}
                  onClick={() => onChange((current) => ({ ...current, confirmWithdrawal: false }))}>Keep override</Button>
                <Button type="button" disabled={saving || state.conflict} onClick={onWithdraw}>{saving ? "Withdrawing…" : "Withdraw override"}</Button>
              </div>
            </div>
          ) : (
            <>
          <label className="grid gap-1.5 text-sm font-medium text-text-soft">{state.active ? "Replacement comment" : "Override comment"}<textarea value={state.comment_text} onChange={(event) => onChange((current) => ({ ...current, comment_text: event.target.value }))} rows={5} maxLength={2000} className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-sm text-text outline-none focus:border-primary" required /></label>
          <label className="grid gap-1.5 text-sm font-medium text-text-soft">Audit reason<textarea value={state.reason} onChange={(event) => onChange((current) => ({ ...current, reason: event.target.value }))} rows={3} maxLength={1000} className="w-full rounded-xl border border-border bg-surface px-3 py-2 text-sm text-text outline-none focus:border-primary" required /></label>
          <div className="flex justify-end gap-2"><Button type="button" variant="outline" disabled={saving} onClick={onClose}>Cancel</Button><Button type="submit" disabled={saving || state.conflict || state.loading || Boolean(state.loadError)}>{saving ? "Saving..." : "Record override"}</Button></div>
            </>
          )}
        </form>
      ) : null}
    </Modal>
  );
}
