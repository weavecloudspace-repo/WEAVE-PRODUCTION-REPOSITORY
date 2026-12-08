import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import { ArrowLeft, Layers, RotateCw, Trash2, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import AcademicJobFilters from "../../features/academic-jobs/AcademicJobFilters";
import JobOutcomeModal from "../../features/academic-jobs/JobOutcomeModal";
import JobProgress, { JobStatus } from "../../features/academic-jobs/JobProgress";
import { jobLabel } from "../../features/academic-jobs/jobDisplay";
import { waitForJobPresentation } from "../../features/academic-jobs/jobPresentation";
import { useJobEvents } from "../../features/academic-jobs/useJobEvents";
import { useToast } from "../../hooks/useToast";
import { ACADEMIC_JOBS_CHANGED, academicJobsService, teacherCommentJobsService } from "../../services/academicJobsService";
import { getErrorMessage } from "../../services/api";
import { getCachedDashboardBundle } from "../../services/dashboardSessionCache";

const PAGE_SIZE = 25;
const OUTCOME_PAGE_SIZE = 25;
const empty = { items: [], total: 0 };
const recordList = (value) => Array.isArray(value) ? value : [];
const retryAllowed = () => true;

function loadOutcomePage({ detailKey, selectedId, outcomeOffset, outcomeFilter, client, kindPrefix, force }) {
  return getCachedDashboardBundle(
    detailKey,
    async () => {
      // The shared cache owns the request; closing one view stops rendering
      // without cancelling a read that a reopened view can still reuse.
      const job = await client.detail(selectedId, {
        offset: outcomeOffset, limit: OUTCOME_PAGE_SIZE, outcomeStatus: outcomeFilter,
      });
      if (!job?.kind?.startsWith(kindPrefix)) {
        throw new Error("This job could not be opened in this workspace.");
      }
      return job;
    },
    { ttlMs: 30000, persist: false, force },
  );
}

function JobPeriod({ job }) {
  const period = [job.session_name || job.session_label, job.term_name || job.term_label].filter(Boolean).join(" · ");
  const created = job.created_at ? new Date(job.created_at).toLocaleString() : "";
  return <span className="mt-0.5 block text-xs font-normal text-text-muted">{[period, created].filter(Boolean).join(" · ")}</span>;
}

export default function AcademicJobsPage({ category, canRetry = retryAllowed }) {
  const isReport = category === "reports";
  const isTeacher = category === "teacher-comments";
  const client = isTeacher ? teacherCommentJobsService : academicJobsService;
  const apiCategory = isTeacher ? undefined : category;
  const kindPrefix = isTeacher ? "teacher_comment." : isReport ? "report." : "result.";
  const title = isTeacher ? "Comment Jobs" : isReport ? "Report Card Jobs" : "Result Jobs";
  const workspace = isTeacher ? "/teacher/student-comments" : isReport ? "/admin/academic/report-cards" : "/admin/academic/results";
  const [params, setParams] = useSearchParams();
  const [openJobId, setOpenJobId] = useState(null);
  const linkedJobId = params.get("job");
  const selectedId = openJobId || linkedJobId;
  const showDetails = Boolean(openJobId || (linkedJobId && params.get("details") === "1"));
  const [page, setPage] = useState(0);
  const [filters, setFilters] = useState({});
  const [outcomePage, setOutcomePage] = useState(null);
  const outcomeFilter = outcomePage?.id === selectedId ? outcomePage.filter : "skipped";
  const outcomeOffset = outcomePage?.id === selectedId ? outcomePage.offset : 0;
  const [list, setList] = useState(null);
  const [selected, setSelected] = useState(null);
  const [detailIssue, setDetailIssue] = useState(null);
  const [error, setError] = useState("");
  useDashboardStartupPending(!list && !error, "Loading jobs...");
  const [retrying, setRetrying] = useState("");
  const [retryIssue, setRetryIssue] = useState(null);
  const [confirmClear, setConfirmClear] = useState(false);
  const [clearing, setClearing] = useState(false);
  const request = useRef(null);
  const detailRequest = useRef(null);
  const { showSuccess, showError } = useToast();

  const jobs = recordList(list?.items);
  const rowPreview = jobs.find(({ id }) => id === selectedId);
  const rowVersion = rowPreview?.updated_at || "";
  const detailKey = `academic-job-outcomes:${category}:${selectedId}:${outcomeFilter}:${outcomeOffset}:${rowVersion}`;

  const refreshList = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    try {
      const collection = await client.list({ ...filters, category: apiCategory, limit: PAGE_SIZE, offset: page * PAGE_SIZE, signal });
      const hold = waitForJobPresentation(recordList(collection?.items), signal);
      if (hold) await hold;
      if (signal.aborted) return;
      setList(collection ?? empty);
      setError("");
    } catch (error) {
      if (!signal.aborted) setError(getErrorMessage(error, "Could not load jobs."));
    }
  }, [apiCategory, client, filters, page]);

  const refreshDetails = useCallback(async ({ force = false } = {}) => {
    if (!selectedId) return;
    detailRequest.current?.abort();
    const controller = new AbortController();
    detailRequest.current = controller;
    const { signal } = controller;
    try {
      const detail = await loadOutcomePage({ detailKey, selectedId, outcomeOffset, outcomeFilter, client, kindPrefix, force });
      const hold = waitForJobPresentation([detail], signal);
      if (hold) await hold;
      if (signal.aborted) return;
      setSelected({ ...detail, detailKey, outcomeFilter, outcomeOffset });
      setDetailIssue(null);
    } catch (error) {
      if (!signal.aborted) setDetailIssue({ detailKey, message: getErrorMessage(error, "Could not load job details.") });
    }
  }, [client, detailKey, kindPrefix, outcomeFilter, outcomeOffset, selectedId]);

  useJobEvents(refreshList);
  useJobEvents(refreshDetails, showDetails || Boolean(selectedId && !rowPreview));
  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => () => detailRequest.current?.abort(), [detailKey, showDetails]);

  function updateFilters(nextFilters) {
    setFilters(nextFilters);
    setPage(0);
    setOpenJobId(null);
    if (linkedJobId) {
      const nextParams = new URLSearchParams(params);
      nextParams.delete("job");
      nextParams.delete("details");
      setParams(nextParams, { replace: true });
    }
  }

  async function retry(job) {
    if (!canRetry(job) || !job.retryable || retrying || job.status !== "failed") return;
    setRetrying(job.id);
    setRetryIssue(null);
    try {
      await client.retry(job.id);
    } catch (retryError) {
      setRetryIssue({ jobId: job.id, message: getErrorMessage(retryError, "Could not retry this job.") });
    } finally {
      setRetrying("");
    }
  }

  async function clearCompleted() {
    if (clearing) return;
    setClearing(true);
    try {
      const { cleared } = await client.clearCompletedHistory(apiCategory);
      request.current?.abort();
      setConfirmClear(false);
      setPage(0);
      setOpenJobId(null);
      if (linkedJobId) {
        const nextParams = new URLSearchParams(params);
        nextParams.delete("job");
        nextParams.delete("details");
        setParams(nextParams, { replace: true });
      }
      window.dispatchEvent(new Event(ACADEMIC_JOBS_CHANGED));
      showSuccess(cleared
        ? `${cleared} completed ${cleared === 1 ? "job" : "jobs"} cleared from history.`
        : "There are no completed jobs to clear.");
    } catch (clearError) {
      showError(getErrorMessage(clearError, "Could not clear completed jobs."));
    } finally {
      setClearing(false);
    }
  }

  const shown = selected?.id === selectedId ? selected : null;
  const visibleJobs = shown && !jobs.some(({ id }) => id === shown.id) ? [shown, ...jobs] : jobs;
  const count = list?.total ?? 0;
  const modalJob = shown?.detailKey === detailKey ? shown : rowPreview || shown;
  const modalLoading = shown?.detailKey !== detailKey;
  const workspaceTitle = isTeacher ? "Broadsheet" : isReport ? "Report Cards" : "Results";
  const cell = "min-w-0 break-words px-3 py-1.5 lg:table-cell lg:px-4 lg:py-3.5";
  const mobileLabel = "mb-1 block text-xs font-medium text-text-muted lg:hidden";
  const navItem = "rounded-lg px-3 py-2 text-sm font-semibold text-text-muted transition hover:bg-surface-muted hover:text-text";

  function renderJob(job) {
    const isSelected = job.id === selectedId;
    const detailOpen = isSelected && showDetails;
    return (
      <tr
        role="row"
        key={job.id}
        data-selected={isSelected ? "true" : undefined}
        className={`grid grid-cols-2 gap-x-2 rounded-xl border-b border-border/70 px-1 py-2 align-middle lg:table-row lg:p-0 ${isSelected ? "bg-primary-soft/45 outline outline-1 -outline-offset-1 outline-primary/50" : "bg-surface"}`}
      >
        <th role="rowheader" scope="row" className={`${cell} col-span-2 text-left text-sm font-semibold text-text`}>
          {jobLabel(job)}
          <JobPeriod job={job} />
        </th>
        <td role="cell" className={`${cell} text-sm text-text`}>
          <span aria-hidden="true" className={mobileLabel}>Class</span>
          {job.class_name || job.class_label || "Selected class"}
        </td>
        <td role="cell" className={cell}>
          <span aria-hidden="true" className={mobileLabel}>Status</span>
          <JobStatus job={job} />
        </td>
        <td role="cell" className={cell}>
          <span aria-hidden="true" className={mobileLabel}>Progress</span>
          <JobProgress job={job} showBar={false} />
        </td>
        <td role="cell" className={cell}>
          <span aria-hidden="true" className={mobileLabel}>Action</span>
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            {canRetry(job) && job.retryable && job.status === "failed" ? (
              <button
                type="button"
                disabled={Boolean(retrying)}
                onClick={() => retry(job)}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-primary/60 px-2.5 text-sm font-semibold text-primary hover:bg-primary-soft disabled:opacity-60"
              >
                <RotateCw aria-hidden="true" className="h-3.5 w-3.5" /> {retrying === job.id ? "Queueing…" : "Retry"}
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => {
                setOutcomePage(null);
                setOpenJobId(job.id);
              }}
              aria-haspopup="dialog"
              className={`inline-flex min-h-8 items-center gap-1 rounded-md text-sm font-semibold text-primary hover:underline ${canRetry(job) && job.retryable && job.status === "failed" ? "text-xs" : ""}`}
              aria-expanded={detailOpen}
            >
              View details
            </button>
          </div>
          {retryIssue?.jobId === job.id ? <p role="alert" className="mt-2 break-words text-xs text-error">{retryIssue.message}</p> : null}
        </td>
      </tr>
    );
  }

  return (
    <DashboardLayout role={isTeacher ? "teacher" : "admin"} title={workspaceTitle}>
      <div className="min-w-0 space-y-4">
        <nav aria-label={`${workspaceTitle} navigation`} className="flex flex-wrap items-center gap-1 border-b border-border px-0.5 pb-1">
          <Link to={workspace} className={navItem}><ArrowLeft aria-hidden="true" className="mr-1.5 inline h-3.5 w-3.5" />{isTeacher ? "Back to Broadsheet" : "Overview"}</Link>
          {!isTeacher && <Link to={`${workspace}?view=bulk-actions`} className={navItem}>Bulk Actions</Link>}
          <Link to={`${workspace}/jobs`} aria-current="page" className="rounded-lg bg-primary-soft px-3 py-2 text-sm font-semibold text-primary">Jobs</Link>
        </nav>
        <section aria-labelledby="academic-job-heading" className="min-w-0 space-y-4 rounded-2xl border border-border bg-surface p-3 shadow-sm sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="academic-job-heading" className="text-lg font-bold text-text sm:text-xl">{title}</h2>
            <Button variant="outline" size="sm" disabled={!list || clearing} onClick={() => setConfirmClear(true)}>
              <Trash2 aria-hidden="true" className="h-3.5 w-3.5" /> Clear completed
            </Button>
          </div>
          {!isTeacher && (
            <div className="border-b border-border pb-4">
              <AcademicJobFilters filters={filters} onChange={updateFilters} />
            </div>
          )}
          {error ? <p role="alert" className="rounded-xl border border-error/40 bg-error/10 p-3 text-sm text-error">{error}</p> : null}
          {!list && !error ? <p className="text-sm text-text-muted" role="status">Loading jobs…</p> : null}
          {list && !visibleJobs.length ? (
            <div className="flex items-start gap-3 border-t border-border pt-4">
              <Layers aria-hidden="true" className="h-5 w-5 text-primary" />
              <div>
                <p className="text-sm font-semibold text-text">{Object.values(filters).some(Boolean) ? "No matching jobs" : "No jobs yet"}</p>
                <p className="text-sm text-text-muted">{Object.values(filters).some(Boolean) ? "Try changing the filters." : "New jobs will appear here as they are queued."}</p>
              </div>
            </div>
          ) : null}
          {visibleJobs.length ? (
            <table role="table" aria-label={title} className="block w-full text-left lg:table lg:table-fixed lg:border-separate lg:border-spacing-0">
              <colgroup className="hidden lg:table-column-group">
                <col className="w-[28%]" /><col className="w-[14%]" /><col className="w-[20%]" /><col className="w-[20%]" /><col className="w-[18%]" />
              </colgroup>
              <thead role="rowgroup" className="sr-only lg:not-sr-only">
                <tr role="row">
                  {["Operation", "Class", "Status", "Progress", "Action"].map((label) => (
                    <th role="columnheader" scope="col" key={label} className="px-4 py-3 text-xs font-semibold text-text-muted">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody role="rowgroup" className="block divide-y divide-border/70 lg:table-row-group lg:divide-y-0">
                {visibleJobs.map((job) => renderJob(job))}
              </tbody>
            </table>
          ) : null}
          {visibleJobs.some((job) => canRetry(job) && job.status === "failed" && job.retryable) ? (
            <p className="flex items-center gap-2 text-xs text-text-muted"><TriangleAlert aria-hidden="true" className="h-4 w-4 text-warning" /> Retry resumes unfinished records.</p>
          ) : null}
          {count > PAGE_SIZE ? (
            <nav aria-label="Job pages" className="flex flex-wrap items-center gap-2">
              <Button type="button" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
              <span className="text-sm text-text-muted">Page {page + 1} of {Math.ceil(count / PAGE_SIZE)}</span>
              <Button type="button" variant="outline" disabled={(page + 1) * PAGE_SIZE >= count} onClick={() => setPage(page + 1)}>Next</Button>
            </nav>
          ) : null}
        </section>
        <JobOutcomeModal
          job={modalJob}
          open={showDetails}
          loading={modalLoading}
          error={detailIssue?.detailKey === detailKey ? detailIssue.message : ""}
          onRetry={() => refreshDetails({ force: true })}
          onClose={() => {
            setOpenJobId(null);
            setOutcomePage(null);
            if (params.has("details")) {
              const nextParams = new URLSearchParams(params);
              nextParams.delete("details");
              setParams(nextParams, { replace: true });
            }
          }}
          filter={outcomeFilter}
          offset={outcomeOffset}
          pageSize={OUTCOME_PAGE_SIZE}
          onPageChange={(filter, offset) => setOutcomePage({ id: selectedId, filter, offset })}
        />
        <Modal
          open={confirmClear}
          title={isTeacher ? "Clear completed comment jobs?" : isReport ? "Clear completed report card jobs?" : "Clear completed result jobs?"}
          description={isTeacher
            ? "Active and failed jobs stay. This does not remove any student comments."
            : "This clears completed jobs from this history across all filters. Active and failed jobs stay, and no results or report cards are changed."}
          onClose={() => setConfirmClear(false)}
          showClose={!clearing}
          closeOnOverlay={!clearing}
          footer={
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="outline" disabled={clearing} onClick={() => setConfirmClear(false)}>Cancel</Button>
              <Button variant="danger" disabled={clearing} aria-busy={clearing} onClick={clearCompleted}>
                {clearing ? "Clearing…" : "Clear completed"}
              </Button>
            </div>
          }
        />
      </div>
    </DashboardLayout>
  );
}
