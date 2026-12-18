import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import {
  Archive,
  CheckCircle2,
  FilePlus2,
  LockKeyhole,
  RotateCcw,
  Send,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { useToast } from "../../hooks/useToast";
import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { getErrorMessage } from "../../services/api";
import { academicJobsService } from "../../services/academicJobsService";
import { SelectControl, WorkspacePanel } from "./AcademicWorkspacePrimitives";

const asItems = (response) =>
  Array.isArray(response)
    ? response
    : Array.isArray(response?.items)
      ? response.items
      : [];

const classLabel = (item) =>
  item?.display_name ||
  [item?.academic_level_name, item?.arm_label || item?.arm]
    .filter(Boolean)
    .join(" ") ||
  "Unnamed class";

const RESULT_ACTIONS = [
  {
    id: "submit",
    title: "Submit all draft results",
    description:
      "Move every complete draft result in the selected class to submitted. Incomplete rows are skipped.",
    icon: Send,
  },
  {
    id: "approve",
    title: "Approve all submitted results",
    description:
      "Approve submitted results that already have a calculated grade.",
    icon: CheckCircle2,
  },
  {
    id: "lock",
    title: "Finalize all approved results",
    description:
      "Lock approved results for report-card generation. Publication belongs to report cards.",
    icon: LockKeyhole,
  },
  {
    id: "reopen",
    title: "Reopen locked results",
    description:
      "Return locked results to draft for correction and mark affected report cards as outdated.",
    icon: RotateCcw,
    requiresReason: true,
  },
];

const REPORT_CARD_ACTIONS = [
  {
    id: "generate",
    title: "Generate class report cards",
    description:
      "Create missing drafts and refresh outdated drafts for eligible students in the selected class and period. Review skipped students in the job outcome.",
    icon: FilePlus2,
  },
  {
    id: "publish",
    title: "Publish all draft report cards",
    description:
      "Publish every valid, current draft report card in the selected class and period.",
    icon: Send,
  },
  {
    id: "archive",
    title: "Archive class report cards",
    description:
      "Archive current report cards while keeping their history available.",
    icon: Archive,
    requiresReason: true,
  },
  {
    id: "reopen",
    title: "Reopen archived report cards",
    description:
      "Return manually archived current versions to draft. Superseded historical versions remain read-only.",
    icon: RotateCcw,
    requiresReason: true,
  },
];

function BulkAcademicActionsWorkspace({
  domain,
  onContextChange,
  paidAccess = false,
}) {
  const [sessions, setSessions] = useState([]);
  const [terms, setTerms] = useState([]);
  const [classes, setClasses] = useState([]);
  const [filters, setFilters] = useState({
    class_id: "",
    academic_session_id: "",
    academic_term_id: "",
  });
  const [pendingAction, setPendingAction] = useState(null);
  const [reason, setReason] = useState("");
  const [queueError, setQueueError] = useState("");
  const [loading, setLoading] = useState(true);
  useDashboardStartupPending(loading, "Loading academic action options...");
  const [saving, setSaving] = useState(false);
  const { showError } = useToast();

  const loadContext = useCallback(async () => {
    setLoading(true);
    try {
      const [sessionResponse, termResponse, classResponse] = await Promise.all([
        academicService.listSessions({ limit: 100 }),
        academicService.listTerms({ limit: 100 }),
        classService.getClasses({ limit: 100, activeOnly: false }),
      ]);
      const nextSessions = asItems(sessionResponse);
      const nextTerms = asItems(termResponse);
      const nextClasses = asItems(classResponse);
      const currentSession =
        nextSessions.find((item) => item.is_current) || null;
      const currentTerm = nextTerms.find((item) => item.is_current) || null;
      setSessions(nextSessions);
      setTerms(nextTerms);
      setClasses(nextClasses);
      setFilters((current) => ({
        class_id: current.class_id || nextClasses[0]?.id || "",
        academic_session_id:
          current.academic_session_id ||
          currentSession?.id ||
          nextSessions[0]?.id ||
          "",
        academic_term_id:
          current.academic_term_id || currentTerm?.id || nextTerms[0]?.id || "",
      }));
      onContextChange?.({ currentSession, currentTerm });
    } catch (error) {
      showError(getErrorMessage(error, "Could not load bulk action context."));
    } finally {
      setLoading(false);
    }
  }, [onContextChange, showError]);

  useEffect(() => {
    loadContext();
  }, [loadContext]);

  const actions = domain === "results" ? RESULT_ACTIONS : REPORT_CARD_ACTIONS;
  const sessionOptions = sessions.map((item) => ({
    value: item.id,
    label: item.name,
  }));
  const termOptions = terms
    .filter(
      (item) =>
        !filters.academic_session_id ||
        item.academic_session_id === filters.academic_session_id,
    )
    .map((item) => ({
      value: item.id,
      label: String(item.name || "").replaceAll("_", " "),
    }));
  const classOptions = classes.map((item) => ({
    value: item.id,
    label: classLabel(item),
  }));
  const selectedClass = classes.find((item) => item.id === filters.class_id);
  const selectedSession = sessions.find(
    (item) => item.id === filters.academic_session_id,
  );
  const selectedTerm = terms.find(
    (item) => item.id === filters.academic_term_id,
  );

  const contextReady = Boolean(
    filters.class_id && filters.academic_session_id && filters.academic_term_id,
  );

  const modalDescription = useMemo(() => {
    if (!pendingAction) return "";
    return `${pendingAction.description} Scope: ${classLabel(selectedClass)} · ${selectedSession?.name || "No session"} · ${String(selectedTerm?.name || "No term").replaceAll("_", " ")}.`;
  }, [pendingAction, selectedClass, selectedSession, selectedTerm]);

  const runAction = async () => {
    if (!paidAccess) {
      setQueueError("Bulk academic operations require an active paid subscription.");
      return;
    }
    if (saving || !pendingAction || !contextReady) return;
    if (pendingAction.requiresReason && reason.trim().length < 3) {
      setQueueError("Enter a reason of at least 3 characters.");
      return;
    }

    setSaving(true);
    setQueueError("");
    try {
      const base = {
        ...filters,
        ...(pendingAction.requiresReason ? { reason: reason.trim() } : {}),
      };
      if (domain === "results") {
        if (pendingAction.id === "reopen") {
          await academicJobsService.enqueue("result.reopen", {
            ...base,
            confirmation: "BULK_REOPEN_RESULTS",
          });
        } else {
          await academicJobsService.enqueue("result.transition", {
            ...base,
            target_status: {
              submit: "submitted",
              approve: "approved",
              lock: "locked",
            }[pendingAction.id],
            confirmation: "BULK_TRANSITION_RESULTS",
          });
        }
      } else if (pendingAction.id === "generate") {
        await academicJobsService.enqueue("report.generate", {
          ...base,
          apply_default_principal_template: true,
        });
      } else if (pendingAction.id === "publish") {
        await academicJobsService.enqueue("report.publish", {
          ...base,
          confirmation: "BULK_PUBLISH_REPORT_CARDS",
        });
      } else if (pendingAction.id === "archive") {
        await academicJobsService.enqueue("report.archive", {
          ...base,
          confirmation: "BULK_ARCHIVE_REPORT_CARDS",
        });
      } else {
        await academicJobsService.enqueue("report.reopen", {
          ...base,
          confirmation: "BULK_REOPEN_REPORT_CARDS",
        });
      }

      setPendingAction(null);
      setReason("");
    } catch (error) {
      setQueueError(getErrorMessage(error, "Could not queue the bulk action."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      {!paidAccess ? (
        <div className="rounded-2xl border border-info/30 bg-info-soft px-4 py-3 text-sm font-medium text-info">
          Bulk result and report-card actions are available on paid plans.
          Individual academic operations remain available according to the
          current plan.
        </div>
      ) : null}

      <WorkspacePanel
        title={
          domain === "results"
            ? "Bulk result actions"
            : "Bulk report-card actions"
        }
        description="Choose one class and academic period, then apply one lifecycle action to all eligible records. Ineligible records are skipped rather than silently changed."
      >
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          <SelectControl
            label="Class"
            value={filters.class_id}
            onChange={(value) =>
              setFilters((current) => ({
                ...current,
                class_id: value,
              }))
            }
            options={classOptions}
            required
          />
          <SelectControl
            label="Academic session"
            value={filters.academic_session_id}
            onChange={(value) => {
              const nextTerm =
                terms.find(
                  (item) =>
                    item.academic_session_id === value && item.is_current,
                ) || terms.find((item) => item.academic_session_id === value);
              setFilters((current) => ({
                ...current,
                academic_session_id: value,
                academic_term_id: nextTerm?.id || "",
              }));
            }}
            options={sessionOptions}
            required
          />
          <SelectControl
            label="Academic term"
            value={filters.academic_term_id}
            onChange={(value) =>
              setFilters((current) => ({
                ...current,
                academic_term_id: value,
              }))
            }
            options={termOptions}
            required
          />
        </div>
      </WorkspacePanel>

      <div className="grid gap-3 lg:grid-cols-2">
        {actions.map((action) => {
          const Icon = action.icon;
          return (
            <WorkspacePanel
              key={action.id}
              title={action.title}
              description={action.description}
            >
              <div className="flex items-center justify-between gap-4">
                <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-primary-soft text-primary">
                  <Icon className="h-5 w-5" />
                </span>
                <Button
                  type="button"
                  variant={
                    action.id === "archive" || action.id === "reopen"
                      ? "outline"
                      : "default"
                  }
                  disabled={loading || !contextReady || !paidAccess}
                  title={
                    paidAccess
                      ? "Review this class-wide action"
                      : "Requires an active paid subscription"
                  }
                  onClick={() => {
                    setPendingAction(action);
                    setQueueError("");
                    setReason("");
                  }}
                >
                  {paidAccess ? "Review action" : "Paid plan required"}
                </Button>
              </div>
            </WorkspacePanel>
          );
        })}
      </div>

      <Modal
        open={Boolean(pendingAction)}
        title={pendingAction?.title || "Confirm bulk action"}
        description={modalDescription}
        onClose={() => {
          if (!saving) {
            setPendingAction(null);
            setReason("");
          }
        }}
        closeOnOverlay={!saving}
        showClose={!saving}
        footer={
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={saving}
              onClick={() => setPendingAction(null)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              disabled={saving || !paidAccess}
              aria-busy={saving}
              onClick={runAction}
            >
              {saving ? "Queueing…" : "Queue action"}
            </Button>
          </div>
        }
      >
        {queueError ? <p role="alert" className="mb-3 rounded-lg border border-error/30 bg-error/10 px-3 py-2 text-sm text-error">{queueError}</p> : null}
        {pendingAction?.requiresReason ? (
          <label className="block text-sm font-semibold text-text-soft">
            <span className="mb-1.5 block">Reason</span>
            <textarea
              className="input-base min-h-24 resize-y"
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              maxLength={1000}
              placeholder="Explain why this class-wide lifecycle change is needed"
            />
          </label>
        ) : pendingAction?.id === "publish" ? (
          <p className="text-sm text-text-muted">
            Weave will recalculate class positions and reissue affected reports.
            Classmates’ marks and comments stay the same. No position alerts will be sent.
          </p>
        ) : pendingAction?.id === "generate" ? (
          <p className="text-sm text-text-muted">
            New drafts use the matching default principal comment when available. Refreshed drafts keep manual comments and recheck saved templates. If no template matches, the comment is left blank for review. This job does not publish reports.
          </p>
        ) : (
          <p className="text-sm text-text-muted">
            Only records in the correct current lifecycle stage will be changed.
          </p>
        )}
      </Modal>
    </div>
  );
}


export default BulkAcademicActionsWorkspace;
