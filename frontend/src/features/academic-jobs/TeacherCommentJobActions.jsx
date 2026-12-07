import { ChevronDown, FilePenLine, History, Layers, Send } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Dropdown from "../../components/ui/Dropdown";
import Modal from "../../components/ui/Modal";
import { teacherCommentJobsService } from "../../services/academicJobsService";
import { getErrorMessage } from "../../services/api";
import { useTeacherCommentJobAccess } from "./useTeacherCommentJobAccess";

const ACTIONS = [
  {
    kind: "teacher_comment.draft",
    flag: "enabled",
    label: "Create drafts",
    icon: FilePenLine,
    title: "Create comment drafts?",
    confirm: "Queue draft creation",
    detail: "For students with locked results, Weave creates missing drafts from your matching default templates and returns your Needs review comments to Draft. Your existing wording is kept, even if its old template no longer matches. Review those drafts before submitting. Submitted comments and admin overrides stay unchanged.",
  },
  {
    kind: "teacher_comment.submit",
    flag: "submission_enabled",
    label: "Submit drafts",
    icon: Send,
    title: "Submit existing comment drafts?",
    confirm: "Queue draft submission",
    detail: "This submits the eligible drafts already saved for this class and period, making them available for report cards. Review the wording first. New drafts and drafts edited after queueing are not submitted by this job.",
  },
];

const historyLink = "inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-primary hover:bg-primary-soft focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary";

export default function TeacherCommentJobActions({ classId, sessionId, termId, scopeLabel }) {
  const access = useTeacherCommentJobAccess(true);
  const menuId = useId();
  const menuRef = useRef(null);
  const triggerRef = useRef(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirmation, setConfirmation] = useState(null);
  const inFlight = useRef(false);
  const [queueing, setQueueing] = useState(false);
  const [error, setError] = useState("");
  const hasScope = Boolean(classId && sessionId && termId);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const frame = requestAnimationFrame(() => {
      const menu = menuRef.current;
      const first = menu?.querySelector("button:not(:disabled)");
      (first || menu)?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [menuOpen]);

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
    <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
      {access.can_view ? (
        <>
          <Dropdown
            open={menuOpen}
            onOpenChange={(open) => setMenuOpen(hasScope && open)}
            align="left"
            className="w-56 max-w-[calc(100vw-2rem)] rounded-lg"
            trigger={
              <Button type="button" size="small" variant="outline" aria-haspopup="menu"
                aria-expanded={menuOpen} aria-controls={menuOpen ? menuId : undefined} disabled={!hasScope}>
                <Layers ref={triggerRef} aria-hidden="true" className="h-4 w-4" /> Bulk actions
                <ChevronDown aria-hidden="true" className="h-3.5 w-3.5" />
              </Button>
            }
          >
            <div id={menuId} ref={menuRef} role="menu" aria-label="Bulk comment actions" tabIndex={-1}
              onKeyDown={(event) => {
                if (event.key === "Tab") {
                  setMenuOpen(false);
                  triggerRef.current?.closest("button")?.focus({ preventScroll: true });
                  return;
                }
                if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
                event.preventDefault();
                const choices = [...event.currentTarget.querySelectorAll("button:not(:disabled)")];
                if (!choices.length) return;
                const current = choices.indexOf(document.activeElement);
                const next = event.key === "Home" ? 0
                  : event.key === "End" ? choices.length - 1
                    : (current < 0 ? (event.key === "ArrowDown" ? 0 : choices.length - 1)
                      : (current + (event.key === "ArrowDown" ? 1 : -1) + choices.length) % choices.length);
                choices[next]?.focus({ preventScroll: true });
              }}>
              {ACTIONS.map((action) => {
                const Icon = action.icon;
                const enabled = hasScope && access[action.flag];
                return (
                  <button key={action.kind} type="button" role="menuitem" tabIndex={-1}
                    disabled={!enabled} aria-haspopup="dialog"
                    className="flex min-h-11 w-full items-center gap-2 rounded-md px-3 text-left text-sm font-medium text-text hover:bg-surface-muted focus-visible:bg-surface-muted disabled:opacity-50"
                    onClick={() => {
                      setMenuOpen(false);
                      triggerRef.current?.closest("button")?.focus({ preventScroll: true });
                      setError("");
                      setConfirmation({
                        action,
                        label: scopeLabel,
                        scope: { class_id: classId, academic_session_id: sessionId, academic_term_id: termId },
                      });
                    }}>
                    <Icon aria-hidden="true" className="h-4 w-4 shrink-0" />
                    <span className="flex-1">{action.label}</span>
                    {!enabled && <span className="text-xs text-text-muted">Unavailable</span>}
                  </button>
                );
              })}
            </div>
          </Dropdown>
          <Link to="/teacher/student-comments/jobs" className={historyLink}>
            <History aria-hidden="true" className="h-4 w-4" /> Comment Jobs
          </Link>
          {!hasScope && <p className="text-xs text-text-muted">Select a class and term to use bulk actions.</p>}
        </>
      ) : (
        <p role={access.loading ? "status" : undefined} className="text-xs text-text-muted">
          {access.loading ? "Checking bulk comment access…" : unavailable}
        </p>
      )}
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
    </div>
  );
}
