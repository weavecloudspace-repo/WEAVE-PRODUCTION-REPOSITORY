import { FilePenLine, History, Send } from "lucide-react";
import { useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { teacherCommentJobsService } from "../../services/academicJobsService";
import { getErrorMessage } from "../../services/api";
import { useTeacherCommentJobAccess } from "./useTeacherCommentJobAccess";

const ACTIONS = [
  {
    kind: "teacher_comment.draft",
    flag: "enabled",
    label: "Create drafts",
    description: "Fill missing comments using your default templates. Nothing is submitted.",
    icon: FilePenLine,
    title: "Create comment drafts?",
    confirm: "Queue draft creation",
    detail: "Weave uses your matching default templates for students with locked results who don’t have a comment. Existing comments stay unchanged.",
  },
  {
    kind: "teacher_comment.submit",
    flag: "submission_enabled",
    label: "Submit drafts",
    description: "Submit existing comment drafts after you review them.",
    icon: Send,
    title: "Submit existing comment drafts?",
    confirm: "Queue draft submission",
    detail: "This submits the eligible drafts already saved for this class and period, making them available for report cards. Review the wording first. New drafts and drafts edited after queueing are not submitted by this job.",
  },
];

const historyLink = "inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-primary hover:bg-primary-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary";

export default function TeacherCommentJobActions({ classId, sessionId, termId, scopeLabel }) {
  const access = useTeacherCommentJobAccess(true);
  const headingId = useId();
  const [confirmation, setConfirmation] = useState(null);
  const inFlight = useRef(false);
  const [queueing, setQueueing] = useState(false);
  const [error, setError] = useState("");
  const hasScope = Boolean(classId && sessionId && termId);

  async function queueConfirmedAction() {
    if (!confirmation || inFlight.current || !access[confirmation.action.flag]) return;
    inFlight.current = true;
    setQueueing(true);
    setError("");
    try {
      await teacherCommentJobsService.enqueue(confirmation.action.kind, confirmation.scope);
      setConfirmation(null);
    } catch (requestError) {
      setError(getErrorMessage(requestError, "Could not queue the comment job."));
    } finally {
      inFlight.current = false;
      setQueueing(false);
    }
  }

  const unavailable = access.error
    ? "Could not check access to bulk comment jobs. Refresh and try again."
    : !access.can_view
      ? "Bulk comment jobs are not available for this account or school."
      : "";

  return (
    <section aria-labelledby={headingId} className="space-y-4 rounded-lg border border-border bg-surface p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 id={headingId} className="font-semibold text-text">Bulk comments</h2>
          <p className="mt-1 text-sm text-text-muted">
            {hasScope ? scopeLabel || "Selected class and term" : "Select a class, academic session, and term."}
          </p>
        </div>
        {access.can_view && (
          <Link to="/teacher/student-comments/jobs" className={historyLink}>
            <History aria-hidden="true" className="h-4 w-4" /> Comment Jobs
          </Link>
        )}
      </div>
      {access.loading ? <p role="status" className="text-sm text-text-muted">Checking access…</p> : unavailable && (
        <p className="text-sm text-text-muted">{unavailable}</p>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        {ACTIONS.map((action) => {
          const Icon = action.icon;
          return (
            <div key={action.kind} className="flex flex-col items-start justify-between gap-3 rounded-lg border border-border p-3">
              <p className="text-sm text-text-muted">{action.description}</p>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={!hasScope || !access.can_view || !access[action.flag]}
                  aria-haspopup="dialog"
                  onClick={() => {
                    setError("");
                    setConfirmation({
                      action,
                      label: scopeLabel,
                      scope: { class_id: classId, academic_session_id: sessionId, academic_term_id: termId },
                    });
                  }}
                >
                  <Icon aria-hidden="true" className="h-4 w-4" /> {action.label}
                </Button>
                {!access.loading && access.can_view && !access[action.flag] && (
                  <span className="text-xs text-text-muted">Not enabled yet</span>
                )}
              </div>
            </div>
          );
        })}
      </div>
      <Modal
        open={Boolean(confirmation)}
        title={confirmation?.action.title}
        description={confirmation?.label || "Selected class and term"}
        closeOnOverlay={!queueing}
        showClose={!queueing}
        onClose={() => { if (!queueing) setConfirmation(null); }}
        footer={
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={queueing} onClick={() => setConfirmation(null)}>Cancel</Button>
            <Button type="button" disabled={queueing || !confirmation || !access[confirmation.action.flag]} aria-busy={queueing} onClick={queueConfirmedAction}>
              {queueing ? "Queueing…" : confirmation?.action.confirm}
            </Button>
          </div>
        }
      >
        <p className="text-sm leading-6 text-text-muted">{confirmation?.action.detail}</p>
        {error && <p role="alert" className="mt-3 rounded-lg border border-error/30 bg-error-soft px-3 py-2 text-sm text-error">{error}</p>}
      </Modal>
    </section>
  );
}
