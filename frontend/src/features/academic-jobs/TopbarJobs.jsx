import { ChevronRight, X } from "lucide-react";
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Dropdown from "../../components/ui/Dropdown";
import Modal from "../../components/ui/Modal";
import { ACADEMIC_JOBS_CHANGED, TEACHER_COMMENT_JOB_FINISHED, academicJobsService, teacherCommentJobsService } from "../../services/academicJobsService";
import { bulkImportService } from "../../services/bulkImport.service";
import { playDashboardSound } from "../../utils/dashboardSounds";
import { createJobBatchProgress, jobBatchLabel } from "./jobBatchProgress";
import JobsRingButtonContent from "./JobsRingButtonContent";
import JobCatchUpModal from "./JobCatchUpModal";
import { receiptForJob } from "./jobCatchUp";
import { useJobCatchUp, useNoticeDialogAvailability } from "./useJobCatchUp";
import JobCompletionNotice from "./JobCompletionNotice";
import { completionCopy, isJobOutcome, latestJobOutcome } from "./jobCompletion";
import JobProgress, { JobStatus } from "./JobProgress";
import { canCancelAcademicJob, importJobForDisplay, isActiveJob, isTeacherCommentJob, jobLabel, jobPath } from "./jobDisplay";
import { waitForJobAcknowledgements, waitForJobPresentation } from "./jobPresentation";
import { subscribeJobUpdates } from "./useJobEvents";

const LIMIT = 50;
const ringButton = "relative inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-header-surface/90 text-header-muted transition hover:bg-header-hover hover:text-header-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary";
const pageItems = (page) => Array.isArray(page?.items) ? page.items : [];

async function allActive(load, signal) {
  const rows = [];
  for (let offset = 0; !signal.aborted; offset += LIMIT) {
    const page = await load(offset);
    const items = pageItems(page);
    rows.push(...items);
    if (items.length < LIMIT || (Number.isFinite(page.total) && rows.length >= page.total)) break;
  }
  return rows;
}

export default function TopbarJobs({ academic, imports, role = "admin" }) {
  const jobsService = role === "teacher" ? teacherCommentJobsService : academicJobsService;
  const [jobs, setJobs] = useState([]);
  const [reconnecting, setReconnecting] = useState(false);
  const [open, setOpen] = useState(false);
  const [cancelTarget, setCancelTarget] = useState(null);
  const [cancelling, setCancelling] = useState(false);
  const [cancelError, setCancelError] = useState("");
  const [checkingCount, setCheckingCount] = useState(0);
  const [latest, setLatest] = useState(null);
  const [progress, setProgress] = useState(() => createJobBatchProgress().snapshot());
  const anchorRef = useRef(null);
  const presented = useRef(new WeakSet());
  const activity = useRef(null);
  const blocked = useNoticeDialogAvailability();
  const { items: catchUp, close: closeCatchUp, view: viewCatchUp, acknowledge, reserveLive } = useJobCatchUp(blocked, role);
  const onNoticeShown = useCallback((job) => {
    if (presented.current.has(job)) return;
    presented.current.add(job);
    playDashboardSound(completionCopy(job).tone === "warning" ? "attention" : "job");
  }, []);
  const completion = latest?.dismissed ? null : latest?.job;
  const dismissCompletion = useCallback((job, shouldAcknowledge = true) => {
    if (shouldAcknowledge) acknowledge([receiptForJob(job)]);
    setLatest((current) => current?.job === job ? { ...current, dismissed: true } : current);
  }, [acknowledge]);
  const showCompletion = useEffectEvent((job) => {
    if (reserveLive(receiptForJob(job))) setLatest((current) => latestJobOutcome(current, job));
  });

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let previous = { academic: [], imports: [] };
    let loading = false;
    let dirty = false;
    let initialized = false;

    // The active list cannot include a terminal job. Verify it by ID once
    // before announcing it, even when duplicate realtime signals arrive.
    const checking = new Set();
    const seen = new Map();
    const batch = createJobBatchProgress();
    const publishProgress = () => setProgress(batch.snapshot());
    const checkTerminal = (id, isImport = false) => {
      const key = `${isImport ? "import" : "academic"}:${id}`;
      if (checking.has(key)) return;
      checking.add(key);
      batch.verify(key);
      publishProgress();
      let verified = false;
      setCheckingCount(checking.size);
      const detail = isImport
        ? bulkImportService.getJob(id, { signal, force: true })
        : jobsService.detail(id, { signal, limit: 1 });
      detail.then(async (current) => {
        const hold = waitForJobPresentation([current], signal);
        if (hold) await hold;
        if (signal.aborted || !isJobOutcome(current)) return;
        const statusKey = `${current.status}:${current.finished_at || current.completed_at || current.updated_at || current.attempt || ""}`;
        if (seen.get(key) === statusKey) return;
        verified = true;
        const outcome = isImport ? { ...current, kind: "import" } : current;
        const status = current.status === "completed" && completionCopy(outcome).tone === "warning"
          ? "partially_completed"
          : current.status;
        batch.settle(key, status, outcome);
        publishProgress();
        seen.set(key, statusKey);
        showCompletion(outcome);
        if (isTeacherCommentJob(outcome)) {
          window.dispatchEvent(new CustomEvent(TEACHER_COMMENT_JOB_FINISHED, { detail: outcome }));
        }
      }).catch(() => {}).finally(() => {
        checking.delete(key);
        if (signal.aborted) return;
        if (!verified) {
          batch.settle(key);
          publishProgress();
        }
        setCheckingCount(checking.size);
      });
    };

    const refresh = async () => {
      if (loading) {
        dirty = true;
        return;
      }
      loading = true;
      do {
        dirty = false;
        const [academicResult, importResult] = await Promise.allSettled([
          academic ? allActive((offset) => jobsService.list({ active: true, limit: LIMIT, offset, signal }), signal) : [],
          imports ? allActive((skip) => bulkImportService.listJobs({ active: true, limit: LIMIT, skip, signal }), signal) : [],
        ]);
        if (signal.aborted) return;
        const next = {
          academic: academicResult.status === "fulfilled" ? academicResult.value.filter(isActiveJob) : previous.academic,
          imports: importResult.status === "fulfilled" ? importResult.value.map(importJobForDisplay).filter(Boolean) : previous.imports,
        };
        const departed = ["academic", "imports"].flatMap((category) => {
          const activeIds = new Set(next[category].map(({ id }) => id));
          return previous[category]
            .filter(({ id }) => !activeIds.has(id))
            .map(({ id }) => ({ id, category }));
        });
        // An active-only response does not include the terminal row. Hold its
        // visible acknowledgement briefly, then resolve the real outcome by ID.
        const hold = waitForJobAcknowledgements(departed.map(({ id }) => id), signal);
        const snapshotBeforeHold = previous;
        if (hold) await hold;
        if (signal.aborted) return;
        if (hold && (dirty || snapshotBeforeHold !== previous)) {
          dirty = true;
          continue;
        }
        const active = [...next.academic, ...next.imports].sort(
          (a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")),
        );
        batch.observe(active);
        publishProgress();
        setJobs(active);
        if (!active.length) setOpen(false);
        if (initialized) {
          for (const { id, category } of departed) checkTerminal(id, category === "imports");
        }
        previous = next;
        initialized = true;
      } while (dirty);
      loading = false;
    };
    const seedAcknowledgedJob = ({ detail }) => {
      if (!detail?.id) return;
      const isImport = detail.kind === "import";
      if (!isImport && isTeacherCommentJob(detail) !== (role === "teacher")) return;
      if (!isImport && academic && detail.status === "cancelled") {
        checkTerminal(detail.id);
        refresh();
        return;
      }
      if ((isImport && !imports) || (!isImport && (!academic || !isActiveJob(detail)))) return;
      const category = isImport ? "imports" : "academic";
      const job = isImport
        ? importJobForDisplay({ ...detail, status: "processing", background_started: false })
        : detail;
      if (!previous[category].some(({ id }) => id === job.id)) {
        previous = { ...previous, [category]: [job, ...previous[category]] };
        initialized = true;
        batch.observe([job], { acknowledged: true });
        publishProgress();
        setJobs((current) => current.some(({ id }) => id === job.id) ? current : [job, ...current]);
      }
    };
    window.addEventListener(ACADEMIC_JOBS_CHANGED, seedAcknowledgedJob);
    const stop = subscribeJobUpdates(refresh, (status) => {
      setReconnecting(["disconnected", "error", "unavailable"].includes(status));
    }, (message) => {
      // A short teacher job can finish between active-list reads on another device.
      if (role === "teacher" && academic && message?.type === "academic_job.changed" &&
          message.data?.job_id && ["completed", "failed", "cancelled"].includes(message.data.status)) {
        checkTerminal(message.data.job_id);
      }
      // A short import can finish before its first active-list refresh.
      if (imports && ["bulk_import.completed", "bulk_import.partially_completed", "bulk_import.failed", "bulk_import.cancelled"].includes(message?.type) && message.data?.job_id) {
        checkTerminal(message.data.job_id, true);
      }
    });
    refresh();
    return () => {
      controller.abort();
      window.removeEventListener(ACADEMIC_JOBS_CHANGED, seedAcknowledgedJob);
      stop();
    };
  }, [academic, imports, jobsService, role]);

  const closeCancel = () => {
    if (cancelling) return;
    setCancelTarget(null);
    setCancelError("");
  };
  const queuedCancelTarget = cancelTarget && jobs.find(({ id }) => id === cancelTarget.id);
  const canConfirmCancel = canCancelAcademicJob(queuedCancelTarget);
  const confirmCancel = async () => {
    if (cancelling || !canConfirmCancel) return;
    setCancelling(true);
    setCancelError("");
    try {
      await jobsService.cancel(cancelTarget.id);
      setCancelTarget(null);
    } catch (err) {
      setCancelError(err?.message || "Could not cancel this job. It may have already started.");
    } finally {
      setCancelling(false);
    }
  };

  if (!jobs.length && !completion && !checkingCount && !catchUp.length && !cancelTarget) return null;

  const summary = jobBatchLabel(progress);

  return (
    <>
    <Modal
      open={Boolean(cancelTarget)}
      title="Cancel this job?"
      description={cancelTarget ? jobLabel(cancelTarget) : undefined}
      onClose={closeCancel}
      closeOnOverlay={!cancelling}
      footer={(
        <>
          <Button type="button" variant="outline" disabled={cancelling} onClick={closeCancel}>Keep job</Button>
          <Button type="button" variant="danger" disabled={cancelling || !canConfirmCancel} aria-busy={cancelling} onClick={confirmCancel}>
            {cancelling ? "Cancelling…" : "Cancel this job"}
          </Button>
        </>
      )}
    >
      <p className="text-sm text-text-soft">
        {canConfirmCancel
          ? "This removes the queued job before it starts. It does not undo any saved work."
          : "This job is no longer available to cancel."}
      </p>
      {cancelError ? <p role="alert" className="mt-3 text-sm text-error">{cancelError}</p> : null}
    </Modal>
    {!blocked ? <JobCatchUpModal items={catchUp} onClose={closeCatchUp} onView={viewCatchUp} /> : null}
    {jobs.length || completion || checkingCount ? <div ref={anchorRef} data-job-motion="button" className="shrink-0">
      {jobs.length ? (
        <Dropdown
          align="right"
          className="w-80 max-w-[calc(100vw-1rem)]"
          open={open}
          onOpenChange={setOpen}
          trigger={
            <button
              type="button"
              aria-expanded={open}
              aria-label={`Background jobs, ${jobs.length} active. ${summary}`}
              className={ringButton}
            >
              <JobsRingButtonContent
                progress={progress}
                active={jobs.length}
                running={jobs.some(({ status }) => status === "running")}
              />
            </button>
          }
        >
          <div className="flex items-start justify-between gap-2 px-2 pb-2 pt-1">
            <div>
              <p className="text-sm font-semibold text-text">Background jobs</p>
              <p className="mt-0.5 text-xs font-medium text-text" role="status">{summary}</p>
              <p className="text-xs text-text-muted" role="status">
                {reconnecting ? "Live updates disconnected. Reconnecting…" : "Select a job to open its page."}
              </p>
            </div>
            <button
              type="button"
              aria-label="Close jobs"
              onClick={() => setOpen(false)}
              className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-text-muted hover:bg-surface-muted hover:text-text"
            >
              <X aria-hidden="true" className="h-4 w-4" />
            </button>
          </div>
          {completion && open ? (
            <JobCompletionNotice anchorRef={anchorRef} job={completion} onDismiss={dismissCompletion} onShown={onNoticeShown} activity={activity} inline />
          ) : null}
          {/* The viewport-capped Dropdown is the only scroll area. */}
          <ul className="divide-y divide-border">
            {jobs.map((job) => (
              <li key={`${job.kind}:${job.id}`} className="flex items-start gap-1">
                <Link to={jobPath(job)} onClick={() => setOpen(false)} className="flex min-w-0 flex-1 items-center gap-2 rounded-xl px-2 py-2.5 hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-semibold text-text">{jobLabel(job)}</p>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="min-w-0 truncate text-xs text-text-muted">
                        {[job.class_name || job.class_label || (job.kind === "import" ? "Import History" : "Class"), job.term_name || job.term_label].filter(Boolean).join(" · ")}
                      </span>
                      <JobStatus job={job} />
                    </div>
                    {job.status === "running" ? <JobProgress job={job} compact /> : null}
                  </div>
                  <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-text-muted" />
                </Link>
                {canCancelAcademicJob(job) ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="mt-2 shrink-0"
                    aria-label={`Cancel ${jobLabel(job)}`}
                    onClick={() => {
                      setCancelError("");
                      setCancelTarget(job);
                    }}
                  >Cancel</Button>
                ) : null}
              </li>
            ))}
          </ul>
        </Dropdown>
      ) : completion ? (
        <Link to={jobPath(completion)} onClick={() => dismissCompletion(completion)} aria-label={`View latest finished job. ${summary}`} className={ringButton}>
          <JobsRingButtonContent progress={progress} outcome={completionCopy(completion).tone} />
        </Link>
      ) : (
        <span role="status" aria-label="Checking job outcomes" className={ringButton}>
          <JobsRingButtonContent progress={progress} />
        </span>
      )}
      {completion && !open ? (
        <JobCompletionNotice anchorRef={anchorRef} job={completion} onDismiss={dismissCompletion} onShown={onNoticeShown} activity={activity} />
      ) : null}
    </div> : null}
    </>
  );
}
