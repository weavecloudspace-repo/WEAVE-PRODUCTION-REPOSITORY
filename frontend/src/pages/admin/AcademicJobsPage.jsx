import { ArrowLeft, ListTodo, RotateCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import Button from "../../components/ui/Button";
import AcademicJobFilters from "../../features/academic-jobs/AcademicJobFilters";
import JobProgress, { JobStatus } from "../../features/academic-jobs/JobProgress";
import { jobLabel, jobPath } from "../../features/academic-jobs/jobDisplay";
import { useJobEvents } from "../../features/academic-jobs/useJobEvents";
import { useToast } from "../../hooks/useToast";
import { academicJobsService } from "../../services/academicJobsService";
import { getErrorMessage } from "../../services/api";

const PAGE_SIZE = 25;
const OUTCOME_PAGE_SIZE = 25;
const empty = { items: [], total: 0 };
const recordList = (value) => Array.isArray(value) ? value : [];

function Scope({ job }) {
  const period = [job.session_name || job.session_label, job.term_name || job.term_label].filter(Boolean).join(" · ");
  const name = job.class_name || job.class_label || "Selected class";
  const created = job.created_at ? new Date(job.created_at).toLocaleString() : "";
  return <p className="text-xs text-text-muted">{[name, period, created].filter(Boolean).join(" · ")}</p>;
}

function OutcomeDetails({ details, offset, onOffsetChange }) {
  const outcomes = recordList(details.outcomes).filter((item) => item.status !== "processed" && item.status !== "completed" && item.reason);
  return (
    <div className="space-y-3 border-t border-border pt-3">
      <p className="text-sm text-text-muted">
        {details.processed || 0} succeeded · {details.skipped || 0} skipped
        {details.attempt > 0 ? ` · Attempt ${details.attempt}` : ""}
      </p>
      {details.error ? <p className="break-words text-sm text-error">{details.error}</p> : null}
      {details.skipped ? (
        <details className="rounded-xl border border-border bg-surface-muted/40 p-3">
          <summary className="cursor-pointer text-sm font-semibold text-text">Show skipped records and errors</summary>
          <ul className="mt-2 max-h-60 space-y-1 overflow-y-auto break-words text-sm text-text-muted">
            {outcomes.map((item, index) => <li key={item.target_id || index}>{item.label || item.target_id}: {item.reason}</li>)}
          </ul>
          {details.skipped > OUTCOME_PAGE_SIZE ? (
            <nav aria-label="Skipped record pages" className="mt-2 flex flex-wrap items-center gap-2">
              <Button type="button" variant="outline" size="sm" disabled={!offset} onClick={() => onOffsetChange(Math.max(0, offset - OUTCOME_PAGE_SIZE))}>Previous</Button>
              <span className="text-xs text-text-muted">{offset + 1}–{Math.min(offset + OUTCOME_PAGE_SIZE, details.skipped)} of {details.skipped}</span>
              <Button type="button" variant="outline" size="sm" disabled={offset + OUTCOME_PAGE_SIZE >= details.skipped} onClick={() => onOffsetChange(offset + OUTCOME_PAGE_SIZE)}>Next</Button>
            </nav>
          ) : null}
        </details>
      ) : null}
    </div>
  );
}

export default function AcademicJobsPage({ category }) {
  const isReport = category === "reports";
  const title = isReport ? "Report Card Jobs" : "Result Jobs";
  const workspace = isReport ? "/admin/academic/report-cards" : "/admin/academic/results";
  const [params] = useSearchParams();
  const selectedId = params.get("job");
  const [page, setPage] = useState(0);
  const [filters, setFilters] = useState({});
  const [outcomePage, setOutcomePage] = useState(null);
  const outcomeOffset = outcomePage?.id === selectedId ? outcomePage.offset : 0;
  const [list, setList] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState("");
  const request = useRef(null);
  const selectedHeading = useRef(null);
  const { showSuccess, showError } = useToast();

  const refresh = useCallback(async () => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    const listRequest = academicJobsService.list({ ...filters, category, limit: PAGE_SIZE, offset: page * PAGE_SIZE, signal });
    const detailRequest = selectedId ? academicJobsService.detail(selectedId, { signal, offset: outcomeOffset, limit: OUTCOME_PAGE_SIZE }) : Promise.resolve(null);
    const [collection, detail] = await Promise.allSettled([listRequest, detailRequest]);
    if (signal.aborted) return;
    if (collection.status === "fulfilled") setList(collection.value ?? empty);
    const rightCategory = detail.status === "fulfilled" && detail.value && detail.value.kind.startsWith(isReport ? "report." : "result.");
    setSelected(rightCategory ? detail.value : null);
    if (collection.status === "rejected") setError(getErrorMessage(collection.reason, "Could not load jobs."));
    else if (selectedId && !rightCategory) setError("This job could not be opened in this workspace.");
    else setError("");
  }, [category, filters, isReport, page, selectedId, outcomeOffset]);

  useJobEvents(refresh);
  useEffect(() => () => request.current?.abort(), []);

  const focusedId = selected?.id;
  useEffect(() => {
    if (focusedId === selectedId) selectedHeading.current?.focus({ preventScroll: true });
  }, [focusedId, selectedId]);

  async function retry(job) {
    if (!job.retryable || retrying || job.status !== "failed") return;
    setRetrying(job.id);
    try {
      await academicJobsService.retry(job.id);
      showSuccess("Job queued again. Committed work won’t be repeated.");
    } catch (retryError) {
      showError(getErrorMessage(retryError, "Could not retry this job."));
    } finally {
      setRetrying("");
    }
  }

  const shown = selected?.id === selectedId ? selected : null;
  const jobs = recordList(list?.items).filter(({ id }) => id !== shown?.id);
  const count = list?.total ?? 0;
  const renderJob = (job, isSelected = false) => (
    <article key={job.id} className={`space-y-3 rounded-2xl border p-4 ${isSelected ? "border-primary/50 bg-primary-soft/40" : "border-border bg-surface"}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 break-words">
          <h3 ref={isSelected ? selectedHeading : undefined} tabIndex={isSelected ? -1 : undefined} className="text-sm font-semibold text-text">
            {jobLabel(job)}
          </h3>
          <Scope job={job} />
        </div>
        <JobStatus job={job} />
      </div>
      <JobProgress job={job} compact />
      {isSelected ? <OutcomeDetails details={job} offset={outcomeOffset} onOffsetChange={(offset) => setOutcomePage({ id: job.id, offset })} /> : null}
      <div className="flex flex-wrap items-center gap-2">
        {!isSelected ? <Link to={jobPath(job)} className="rounded-md px-2 py-2 text-sm font-semibold text-primary hover:underline">View details</Link> : null}
        {job.retryable && job.status === "failed" ? (
          <Button type="button" variant="outline" size="sm" disabled={Boolean(retrying)} onClick={() => retry(job)}>
            <RotateCw aria-hidden="true" className="h-4 w-4" /> {retrying === job.id ? "Queueing…" : "Retry"}
          </Button>
        ) : null}
      </div>
    </article>
  );

  return (
    <DashboardLayout role="admin" title={title} description="Follow background progress, review outcomes, and retry eligible failures.">
      <section aria-label={title} className="space-y-4">
        <Link to={workspace} className="inline-flex items-center gap-2 rounded-lg py-2 text-sm font-semibold text-primary hover:underline">
          <ArrowLeft aria-hidden="true" className="h-4 w-4" /> Back to {isReport ? "Report Cards" : "Results"}
        </Link>
        {error ? <p role="alert" className="rounded-xl border border-error/40 bg-error/10 p-3 text-sm text-error">{error}</p> : null}
        {shown ? (
          <section aria-label="Selected job" className="space-y-2">
            <h2 className="text-sm font-semibold text-text">Selected job</h2>
            {renderJob(shown, true)}
          </section>
        ) : null}
        <section aria-label="Recent jobs" className="space-y-2">
          <h2 className="text-sm font-semibold text-text">Recent jobs</h2>
          <AcademicJobFilters filters={filters} onChange={(value) => { setFilters(value); setPage(0); }} />
          {!list && !error ? <p className="text-sm text-text-muted" role="status">Loading jobs…</p> : null}
          {list && !jobs.length && !shown ? (
            <div className="flex items-start gap-3 rounded-2xl border border-border bg-surface p-4">
              <ListTodo aria-hidden="true" className="h-5 w-5 text-primary" />
              <div>
                <p className="text-sm font-semibold text-text">{Object.values(filters).some(Boolean) ? "No matching jobs" : "No jobs yet"}</p>
                <p className="text-sm text-text-muted">{Object.values(filters).some(Boolean) ? "Try changing the filters." : "Only jobs started after this feature was enabled appear here."}</p>
              </div>
            </div>
          ) : null}
          {jobs.map((job) => renderJob(job))}
          {count > PAGE_SIZE ? (
            <nav aria-label="Job pages" className="flex flex-wrap items-center gap-2">
              <Button type="button" variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
              <span className="text-sm text-text-muted">Page {page + 1} of {Math.ceil(count / PAGE_SIZE)}</span>
              <Button type="button" variant="outline" disabled={(page + 1) * PAGE_SIZE >= count} onClick={() => setPage(page + 1)}>Next</Button>
            </nav>
          ) : null}
        </section>
      </section>
    </DashboardLayout>
  );
}
