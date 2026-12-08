import { Layers } from "lucide-react";

export default function JobsRingButtonContent({ progress, active, running = false, outcome }) {
  const done = progress.total ? 100 * progress.completed / progress.total : 0;
  const attention = progress.total ? 100 * progress.attention / progress.total : 0;
  const settled = Math.min(100, done + attention);
  const pending = 100 - settled;
  const sweep = Math.min(12, pending * 0.4);
  const segment = "transition-[stroke-dasharray,stroke-dashoffset] duration-300 motion-reduce:transition-none";
  return (
    <>
      <svg aria-hidden="true" viewBox="0 0 40 40" fill="none" className="pointer-events-none absolute inset-0 h-full w-full -rotate-90" strokeWidth="2">
        <circle cx="20" cy="20" r="17" pathLength="100" stroke="currentColor" className="text-primary/20" />
        {done > 0 ? <circle cx="20" cy="20" r="17" pathLength="100" stroke="currentColor" strokeDasharray={`${done} 100`} className={`text-primary ${segment}`} /> : null}
        {attention > 0 ? <circle cx="20" cy="20" r="17" pathLength="100" stroke="currentColor" strokeDasharray={`${attention} 100`} strokeDashoffset={-done} className={`text-warning ${segment}`} /> : null}
        {running && pending >= 1 ? (
          <circle
            data-job-ring-sweep
            cx="20" cy="20" r="17" pathLength="100"
            stroke="currentColor"
            strokeDasharray={`${sweep} 100`}
            className="text-primary"
            style={{
              "--job-ring-sweep-from": -settled,
              "--job-ring-sweep-to": sweep - 100,
            }}
          />
        ) : null}
      </svg>
      <Layers aria-hidden="true" strokeWidth={2.25} className="h-4 w-4 shrink-0" />
      {active > 0 ? (
        <span aria-hidden="true" className="absolute -right-1 -top-0.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-0.5 text-[9px] font-bold leading-none text-white ring-2 ring-header-surface">
          {active > 99 ? "99+" : active}
        </span>
      ) : outcome ? (
        <span aria-hidden="true" className={`absolute right-0 top-0 h-2.5 w-2.5 rounded-full ring-2 ring-header-surface ${outcome === "warning" ? "bg-warning" : "bg-success"}`} />
      ) : null}
    </>
  );
}
