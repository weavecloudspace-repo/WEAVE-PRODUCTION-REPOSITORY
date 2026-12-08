import { Check, CircleAlert, CircleDashed, Clock3 } from "lucide-react";
import Badge from "../../components/ui/Badge";
import { isEmptyResultJob, jobProgress, jobStatusLabel, reportGenerationCounts } from "./jobDisplay";

export function JobStatus({ job }) {
  const empty = isEmptyResultJob(job);
  const Icon = empty ? CircleAlert : { queued: Clock3, running: CircleDashed, completed: Check, failed: CircleAlert, cancelled: CircleAlert }[job.status];
  return (
    <Badge variant={empty ? "warning" : { queued: "warning", running: "success", completed: "success", failed: "error", cancelled: "warning" }[job.status]}>
      {Icon ? <Icon aria-hidden="true" className="h-3 w-3 shrink-0" /> : null}
      {jobStatusLabel(job)}
    </Badge>
  );
}

export default function JobProgress({ job, compact = false, showBar = true }) {
  if (job.status === "queued") return <p className="text-xs text-text-muted">{job.targets_pending ? "Checks eligible results when the job starts" : "Waiting for the worker"}</p>;
  if (job.status === "cancelled") return <p className="text-xs text-text-muted">{Number(job.processed) > 0 ? "Changes from this run were undone" : "No changes were applied"}</p>;
  if (isEmptyResultJob(job)) return <p className="text-xs text-text-muted">No results changed</p>;
  const counts = reportGenerationCounts(job);
  const { total, done, percent } = jobProgress(job);
  const caption = total ? `${done} of ${total} processed` : "Processing…";
  if (percent == null && job.status !== "running") {
    return <p className="text-xs text-text-muted">{counts ?? `${done} processed`}</p>;
  }
  if (!showBar) return <p className="text-sm tabular-nums text-text-soft">{counts ?? caption}</p>;
  return (
    <div className={compact ? "mt-1.5 space-y-1" : "space-y-2"}>
      <div
        role="progressbar"
        aria-label="Job progress"
        aria-valuemin={0}
        aria-valuemax={total ?? undefined}
        aria-valuenow={total ? done : undefined}
        className="h-2 overflow-hidden rounded-full bg-surface-muted"
      >
        <div
          className={`h-full rounded-full bg-primary motion-safe:transition-[width] ${percent == null ? "w-1/3 motion-safe:animate-pulse" : ""}`}
          style={percent == null ? undefined : { width: `${percent}%` }}
        />
      </div>
      <p className="text-xs tabular-nums text-text-muted">
        {caption}
        {counts ? <span className="block">{counts}</span> : null}
      </p>
    </div>
  );
}
