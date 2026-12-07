import { Check, ChevronRight, X } from "lucide-react";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";

import { useFloatingMenu } from "../../components/ui/useFloatingMenu";
import { useJobFeedbackDismiss } from "../../hooks/useJobFeedbackDismiss";
import { completionCopy } from "./jobCompletion";
import { jobPath } from "./jobDisplay";

export default function JobCompletionNotice({ anchorRef, job, onDismiss }) {
  const panelRef = useRef(null);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const { host, placement } = useFloatingMenu({ anchorRef, panelRef, open: true, align: "right" });
  const positioned = Boolean(placement);
  const { title, detail } = completionCopy(job);

  const { leaving, dismiss } = useJobFeedbackDismiss(onDismiss, 7500, !positioned || hovered || focused);

  if (!host) return null;
  return createPortal(
    <aside
      ref={panelRef}
      aria-label="Job completion"
      style={{ ...placement, visibility: positioned ? "visible" : "hidden" }}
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
      className="fixed z-[60] flex w-[19rem] max-w-[calc(100vw-1rem)] items-start gap-3 rounded-2xl border border-border bg-surface px-3 py-3 text-text shadow-premium"
    >
      <span className="mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full bg-success/10 text-success">
        <Check aria-hidden="true" strokeWidth={2.5} className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <div role="status">
          {positioned ? (
            <>
              <p className="text-sm font-semibold leading-tight">{title}</p>
              <p className="mt-1 break-words text-xs text-text-muted">{detail}</p>
            </>
          ) : null}
        </div>
        <Link to={jobPath(job)} onClick={onDismiss} className="mt-2 inline-flex min-h-7 items-center gap-1 rounded text-xs font-semibold text-primary hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
          View job <ChevronRight aria-hidden="true" className="h-3.5 w-3.5" />
        </Link>
      </div>
      <button type="button" aria-label="Dismiss job completion" onClick={dismiss} className="grid h-7 w-7 shrink-0 place-items-center rounded-md text-text-muted hover:bg-surface-muted hover:text-text focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
        <X aria-hidden="true" className="h-4 w-4" />
      </button>
    </aside>,
    host,
  );
}
