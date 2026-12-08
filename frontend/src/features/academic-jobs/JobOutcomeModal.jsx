import { Check, TriangleAlert } from "lucide-react";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { emptyResultJobMessage, isEmptyResultJob, jobLabel, reportGenerationCounts } from "./jobDisplay";
import { JobStatus } from "./JobProgress";
import { jobOutcomeCopy } from "./jobOutcomeDisplay";

export default function JobOutcomeModal({ job, open, onClose, filter, offset, pageSize, onPageChange, loading: fetching = false, error, onRetry }) {
  if (!open) return null;
  const loading = fetching || !job || job.outcomeFilter !== filter || job.outcomeOffset !== offset;
  const rows = loading ? [] : (job.outcomes || []).filter(({ status }) => status === filter);
  const total = loading ? 0 : job.outcomes_total || 0;
  const empty = isEmptyResultJob(job);
  const skipped = filter === "skipped";
  const scope = [job?.class_name, job?.session_name, job?.term_name].filter(Boolean).join(" · ");

  return (
    <Modal
      open={open}
      title={job ? `${jobLabel(job)} details` : "Job details"}
      description={scope || "Review outcomes for this job."}
      onClose={onClose}
      className="max-w-3xl"
      footer={<div className="flex justify-end"><Button variant="outline" onClick={onClose}>Done</Button></div>}
    >
      <div className="space-y-5">
        {job ? (<>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface-muted/35 px-4 py-3 sm:px-5 sm:py-4">
            <p className="text-sm font-medium text-text">
              {empty ? "No results changed" : (reportGenerationCounts(job) ?? `${job.processed || 0} succeeded · ${job.skipped || 0} skipped`)}
            </p>
            <JobStatus job={job} />
          </div>
          {job.error ? <p role="status" className="rounded-xl border border-error/30 bg-error/10 px-4 py-3 text-sm text-error">{job.error}</p> : null}
          {!empty ? <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter job outcomes">
            <Button size="sm" variant={skipped ? "primary" : "outline"} aria-pressed={skipped} onClick={() => onPageChange("skipped", 0)}>
              Needs attention ({job.skipped || 0})
            </Button>
            <Button size="sm" variant={skipped ? "outline" : "primary"} aria-pressed={!skipped} onClick={() => onPageChange("processed", 0)}>
              Succeeded ({job.processed || 0})
            </Button>
          </div> : null}
        </>) : null}
        {error ? (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-error/30 bg-error/10 px-4 py-4">
            <p role="alert" className="text-sm text-error">{error}</p>
            <Button size="sm" variant="outline" onClick={onRetry}>Try again</Button>
          </div>
        ) : loading ? (
          <p role="status" className="rounded-xl border border-border px-4 py-4 text-sm text-text-muted">Loading outcomes…</p>
        ) : empty ? (
          <p className="rounded-xl border border-border px-4 py-4 text-sm text-text-muted" role="status">
            {emptyResultJobMessage(job)}
          </p>
        ) : rows.length ? (
          <ul className="divide-y divide-border rounded-xl border border-border bg-surface">
            {rows.map((outcome) => {
              const { student, context, message } = jobOutcomeCopy(job, outcome);
              const Icon = outcome.status === "processed" ? Check : TriangleAlert;
              return (
                <li key={outcome.target_id} className="flex items-start gap-3 px-4 py-4 sm:gap-4 sm:px-5">
                  <Icon aria-hidden="true" className={`mt-0.5 h-4 w-4 shrink-0 ${skipped ? "text-warning" : "text-success"}`} />
                  <div className="min-w-0">
                    <p className="break-words text-sm font-semibold text-text">{student}</p>
                    {context ? <p className="mt-0.5 break-words text-xs text-text-muted">{context}</p> : null}
                    <p className="mt-1.5 break-words text-sm leading-6 text-text-muted">{message}</p>
                  </div>
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="rounded-xl border border-border px-4 py-4 text-sm text-text-muted" role="status">
            {skipped ? "No skipped records." : "No successful records yet."}
          </p>
        )}
        {!error && total > pageSize ? (
          <nav aria-label="Job outcome pages" className="flex flex-wrap items-center gap-2">
            <Button size="sm" variant="outline" disabled={!offset} onClick={() => onPageChange(filter, Math.max(0, offset - pageSize))}>Previous</Button>
            <span className="text-xs text-text-muted">{offset + 1}–{Math.min(offset + pageSize, total)} of {total}</span>
            <Button size="sm" variant="outline" disabled={offset + pageSize >= total} onClick={() => onPageChange(filter, offset + pageSize)}>Next</Button>
          </nav>
        ) : null}
      </div>
    </Modal>
  );
}
