import Badge from "../../components/ui/Badge";
import { jobProgress, jobStatusLabel } from "./jobDisplay";

export function JobStatus({ job }) {
  return <Badge variant={{ queued: "warning", running: "info", completed: "success", failed: "error" }[job.status]}>{jobStatusLabel(job)}</Badge>;
}

export default function JobProgress({ job, compact = false }) {
  if (job.status === "queued") return <p className="text-xs text-text-muted">Waiting for the worker</p>;
  const { total, done, percent } = jobProgress(job);
  if (percent == null && job.status !== "running") {
    return <p className="text-xs text-text-muted">{done} processed</p>;
  }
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
        {total ? `${done} of ${total} processed` : "Processing…"}
      </p>
    </div>
  );
}
