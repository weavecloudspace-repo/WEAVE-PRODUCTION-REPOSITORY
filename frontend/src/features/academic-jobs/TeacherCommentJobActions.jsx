import { History, Layers } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { teacherCommentJobsService } from "../../services/academicJobsService";
import { getErrorMessage } from "../../services/api";
import { useTeacherCommentJobAccess } from "./useTeacherCommentJobAccess";

export default function TeacherCommentJobActions({ classId, sessionId, termId, scopeLabel }) {
  const access = useTeacherCommentJobAccess(true);
  const [confirmation, setConfirmation] = useState(null);
  const [queueing, setQueueing] = useState(false);
  const [error, setError] = useState("");

  async function queueDrafts() {
    if (!confirmation || queueing || !access.enabled) return;
    setQueueing(true);
    setError("");
    try {
      await teacherCommentJobsService.enqueue("teacher_comment.draft", confirmation.scope);
      setConfirmation(null);
    } catch (error) {
      setError(getErrorMessage(error, "Could not queue comment drafts."));
    } finally {
      setQueueing(false);
    }
  }

  if (!access.can_view) return null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 mt-3 border-t border-border pt-3">
        {access.enabled && (
          <Button
            type="button"
            size="sm"
            disabled={!classId || !sessionId || !termId}
            aria-haspopup="dialog"
            onClick={() => {
              setError("");
              setConfirmation({
                label: scopeLabel,
                scope: { class_id: classId, academic_session_id: sessionId, academic_term_id: termId },
              });
            }}
          >
            <Layers aria-hidden="true" className="h-4 w-4" /> Bulk Comments
          </Button>
        )}
        <Link
          to="/teacher/student-comments/jobs"
          className="inline-flex min-h-9 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-primary hover:bg-primary-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
        >
          <History aria-hidden="true" className="h-4 w-4" /> Comment Jobs
        </Link>
      </div>
      <Modal
        open={Boolean(confirmation)}
        title="Draft comments for this class?"
        description={confirmation?.label || "Selected class and term"}
        closeOnOverlay={!queueing}
        showClose={!queueing}
        onClose={() => { if (!queueing) setConfirmation(null); }}
        footer={
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={queueing} onClick={() => setConfirmation(null)}>Cancel</Button>
            <Button type="button" disabled={queueing || !access.enabled} aria-busy={queueing} onClick={queueDrafts}>
              {queueing ? "Queueing…" : "Queue comment drafts"}
            </Button>
          </div>
        }
      >
        <p className="text-sm leading-6 text-text-muted">
          Weave uses your matching default comment templates for students with locked results who don’t have a comment.
          This runs in the background. It won’t submit any comments or change existing ones.
        </p>
        {error && <p role="alert" className="mt-3 rounded-lg border border-error/30 bg-error-soft px-3 py-2 text-sm text-error">{error}</p>}
      </Modal>
    </>
  );
}
