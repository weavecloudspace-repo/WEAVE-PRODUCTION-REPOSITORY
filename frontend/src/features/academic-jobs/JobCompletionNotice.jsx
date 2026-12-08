import { Check, ChevronRight, TriangleAlert, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";

import { useFloatingMenu } from "../../components/ui/useFloatingMenu";
import { useJobFeedbackDismiss } from "../../hooks/useJobFeedbackDismiss";
import { countsAsNoticeActivity } from "./jobCatchUp";
import { completionCopy } from "./jobCompletion";
import { jobPath } from "./jobDisplay";

export default function JobCompletionNotice({ anchorRef, job, onDismiss, onShown, activity, inline = false }) {
  const panelRef = useRef(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const { host, placement } = useFloatingMenu({ anchorRef, panelRef, open: !inline, align: "right" });
  const positioned = inline || Boolean(placement);
  const { title, detail, tone } = completionCopy(job);
  const warning = tone === "warning";
  const Icon = warning ? TriangleAlert : Check;
  const dismissCurrent = useCallback((reason = "manual") => {
    onDismiss(job, reason !== "automatic" || activity.current === job);
  }, [activity, job, onDismiss]);

  const { leaving, dismiss } = useJobFeedbackDismiss(dismissCurrent, 8000, !positioned || hovered || focused, job);

  useEffect(() => {
    if ((!inline && !host) || !positioned) return;
    // Match the visual entrance, and cancel if a newer notice replaces it.
    const frame = window.requestAnimationFrame(() => onShown?.(job));
    return () => window.cancelAnimationFrame(frame);
  }, [host, inline, job, onShown, positioned]);

  useEffect(() => {
    if ((!inline && !host) || !positioned || leaving) return;
    const remember = (event) => {
      if (activity.current === job) return;
      const panel = panelRef.current;
      const bounds = panel?.getBoundingClientRect();
      const visible = document.visibilityState === "visible"
        && !document.querySelector('[role="dialog"][aria-modal="true"]')
        && Boolean(bounds?.width && bounds?.height)
        && bounds.top < window.innerHeight && bounds.bottom > 0 && bounds.left < window.innerWidth && bounds.right > 0
        && getComputedStyle(panel).visibility === "visible"
        && panel.contains(document.elementFromPoint(
          Math.max(0, Math.min(window.innerWidth - 1, (bounds.left + bounds.right) / 2)),
          Math.max(0, Math.min(window.innerHeight - 1, (bounds.top + bounds.bottom) / 2)),
        ));
      if (countsAsNoticeActivity(event, { visible, focused: document.hasFocus() })) activity.current = job;
    };
    const events = ["pointermove", "pointerdown", "keydown", "wheel"];
    for (const type of events) window.addEventListener(type, remember, { capture: true, passive: true });
    return () => {
      for (const type of events) window.removeEventListener(type, remember, true);
    };
  }, [activity, host, inline, job, leaving, positioned]);

  if (!inline && !host) return null;
  const notice = (
    <aside
      ref={panelRef}
      aria-label="Job update"
      style={inline ? undefined : { ...placement, visibility: positioned ? "visible" : "hidden" }}
      onPointerEnter={() => setHovered(true)}
      onPointerLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          anchorRef.current?.querySelector("button, a")?.focus({ preventScroll: true });
          dismiss();
        }
      }}
      data-job-motion={positioned ? (leaving ? "leaving" : "drop") : undefined}
      className={`flex items-start gap-3 rounded-2xl border border-border px-3 py-3 text-text ${inline ? "mb-2 bg-surface-muted/50" : "fixed z-[60] w-[19rem] max-w-[calc(100vw-1rem)] bg-surface shadow-premium"}`}
    >
      <span className={`mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full ${warning ? "bg-warning/10 text-warning" : "bg-success/10 text-success"}`}>
        <Icon aria-hidden="true" strokeWidth={2.5} className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <div role="status">
          {positioned ? (
            <div key={`${job.kind}:${job.id}:${job.status}:${job.finished_at || job.completed_at || job.updated_at || ""}`} data-job-motion="swap">
              <p className="text-sm font-semibold leading-tight">{title}</p>
              <p className="mt-1 break-words text-xs text-text-muted">{detail}</p>
            </div>
          ) : null}
        </div>
        <Link to={jobPath(job)} onClick={() => dismissCurrent()} className="mt-2 inline-flex min-h-7 items-center gap-1 rounded text-xs font-semibold text-primary hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
          View job <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
        </Link>
      </div>
      <button type="button" aria-label="Dismiss job update" onClick={() => dismiss()} className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-text-muted hover:bg-surface-muted hover:text-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
        <X aria-hidden="true" className="h-4 w-4" />
      </button>
    </aside>
  );
  return inline ? notice : createPortal(notice, host);
}
