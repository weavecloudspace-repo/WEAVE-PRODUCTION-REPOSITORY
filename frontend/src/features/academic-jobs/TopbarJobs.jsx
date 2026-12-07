import { Check, ChevronRight, Layers, X } from "lucide-react";
import { useCallback, useEffect, useEffectEvent, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";

import Dropdown from "../../components/ui/Dropdown";
import { useToast } from "../../hooks/useToast";
import { ACADEMIC_JOBS_CHANGED, academicJobsService } from "../../services/academicJobsService";
import { bulkImportService } from "../../services/bulkImport.service";
import JobCompletionNotice from "./JobCompletionNotice";
import { completionCopy, isJobWorkspace, JOB_FEEDBACK_TOAST } from "./jobCompletion";
import JobProgress, { JobStatus } from "./JobProgress";
import { importJobForDisplay, isActiveJob, jobLabel, jobPath } from "./jobDisplay";
import { waitForJobAcknowledgements, waitForJobPresentation } from "./jobPresentation";
import { subscribeJobUpdates } from "./useJobEvents";

const LIMIT = 50;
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

export default function TopbarJobs({ academic, imports }) {
  const [jobs, setJobs] = useState([]);
  const [reconnecting, setReconnecting] = useState(false);
  const [open, setOpen] = useState(false);
  const [checkingCount, setCheckingCount] = useState(0);
  const [inlineCompletion, setInlineCompletion] = useState(null);
  const [completions, setCompletions] = useState([]);
  const anchorRef = useRef(null);
  const { pathname } = useLocation();
  const { showSuccess, showWarning } = useToast();
  const completion = completions[0];
  const buttonCompletion = completion || inlineCompletion;
  const dismissCompletion = useCallback(() => setCompletions((current) => current.slice(1)), []);
  const showCompletion = useEffectEvent((job) => {
    if (isJobWorkspace(pathname, job)) {
      const { title, detail } = completionCopy(job);
      showSuccess(`${title}. ${detail}`, JOB_FEEDBACK_TOAST);
      setInlineCompletion(job);
      return;
    }
    setCompletions((current) => [...current, job]);
  });

  // Even an instant completion gets a brief, truthful checked state instead
  // of flashing the active count and immediately removing the button.
  useEffect(() => {
    if (!inlineCompletion) return;
    const timeout = window.setTimeout(() => setInlineCompletion(null), 1200);
    return () => window.clearTimeout(timeout);
  }, [inlineCompletion]);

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
    const completed = new Set();
    const checkTerminal = (id, isImport = false) => {
      const key = `${isImport ? "import" : "academic"}:${id}`;
      if (checking.has(key) || completed.has(key)) return;
      checking.add(key);
      setCheckingCount(checking.size);
      const detail = isImport
        ? bulkImportService.getJob(id, { signal, force: true })
        : academicJobsService.detail(id, { signal, limit: 1 });
      detail.then(async (current) => {
        const hold = waitForJobPresentation([current], signal);
        if (hold) await hold;
        if (signal.aborted) return;
        if (current?.status === "completed") {
          completed.add(key);
          showCompletion(isImport ? { ...current, kind: "import" } : current);
        } else if (current?.status === "failed" || (isImport && current?.status === "partially_completed")) {
          if (isImport) showWarning("Bulk import needs attention. Open Import History for details.", JOB_FEEDBACK_TOAST);
          else showWarning(`${jobLabel(current)} failed. Open its Jobs page for details.`, JOB_FEEDBACK_TOAST);
        }
      }).catch(() => {}).finally(() => {
        checking.delete(key);
        if (!signal.aborted) setCheckingCount(checking.size);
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
          academic ? allActive((offset) => academicJobsService.list({ active: true, limit: LIMIT, offset, signal }), signal) : [],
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
      if ((isImport && !imports) || (!isImport && (!academic || !isActiveJob(detail)))) return;
      const category = isImport ? "imports" : "academic";
      const job = isImport
        ? importJobForDisplay({ ...detail, status: "processing", background_started: false })
        : detail;
      if (!previous[category].some(({ id }) => id === job.id)) {
        previous = { ...previous, [category]: [job, ...previous[category]] };
        initialized = true;
        setJobs((current) => current.some(({ id }) => id === job.id) ? current : [job, ...current]);
      }
    };
    window.addEventListener(ACADEMIC_JOBS_CHANGED, seedAcknowledgedJob);
    const stop = subscribeJobUpdates(refresh, (status) => {
      setReconnecting(["disconnected", "error", "unavailable"].includes(status));
    }, (message) => {
      // A short import can finish before its first active-list refresh.
      if (imports && message?.type === "bulk_import.completed" && message.data?.job_id) {
        checkTerminal(message.data.job_id, true);
      }
    });
    refresh();
    return () => {
      controller.abort();
      window.removeEventListener(ACADEMIC_JOBS_CHANGED, seedAcknowledgedJob);
      stop();
    };
  }, [academic, imports, showWarning]);

  if (!jobs.length && !buttonCompletion && !checkingCount) return null;

  return (
    <div ref={anchorRef} data-job-motion="button" className="shrink-0">
      {jobs.length ? (
        <Dropdown
          className="w-80 max-w-[calc(100vw-1rem)]"
          open={open}
          onOpenChange={setOpen}
          trigger={
            <button
              type="button"
              aria-expanded={open}
              aria-label={`Academic jobs, ${jobs.length} active`}
              className="inline-flex h-10 shrink-0 items-center gap-1 rounded-full bg-header-surface/90 px-2 text-header-muted hover:bg-header-hover hover:text-header-text sm:gap-2 sm:px-3"
            >
              <Layers aria-hidden="true" strokeWidth={2.25} className="h-4 w-4 shrink-0" />
              <span className="hidden text-xs font-semibold lg:inline">Jobs</span>
              <span className="rounded-full bg-primary-soft px-1.5 text-xs font-semibold text-primary">{jobs.length}</span>
            </button>
          }
        >
          <div className="flex items-start justify-between gap-2 px-2 pb-2 pt-1">
            <div>
              <p className="text-sm font-semibold text-text">Academic jobs</p>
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
          <ul className="max-h-[50dvh] divide-y divide-border overflow-y-auto">
            {jobs.map((job) => (
              <li key={`${job.kind}:${job.id}`}>
                <Link to={jobPath(job)} onClick={() => setOpen(false)} className="flex items-center gap-2 rounded-xl px-2 py-2.5 hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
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
              </li>
            ))}
          </ul>
        </Dropdown>
      ) : completion ? (
        <Link to={jobPath(completion)} onClick={dismissCompletion} aria-label="View completed job" className="inline-flex h-10 items-center gap-1.5 rounded-full bg-header-surface/90 px-2 text-header-muted hover:bg-header-hover hover:text-header-text sm:px-3">
          <Layers aria-hidden="true" className="h-4 w-4" />
          <Check aria-hidden="true" data-job-motion="button" className="h-3.5 w-3.5 text-success" />
        </Link>
      ) : (
        <span aria-hidden="true" data-job-motion={inlineCompletion ? "button-completed" : undefined} className="inline-flex h-10 items-center gap-1.5 rounded-full bg-header-surface/90 px-2 text-header-muted sm:px-3">
          <Layers className="h-4 w-4" />
          {inlineCompletion ? <Check data-job-motion="button" className="h-3.5 w-3.5 text-success" /> : null}
        </span>
      )}
      {completion && !open ? (
        <JobCompletionNotice key={`${completion.kind}:${completion.id}`} anchorRef={anchorRef} job={completion} onDismiss={dismissCompletion} />
      ) : null}
    </div>
  );
}
