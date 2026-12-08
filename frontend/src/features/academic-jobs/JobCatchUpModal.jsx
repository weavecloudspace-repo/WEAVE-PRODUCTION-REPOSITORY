import { Check, ChevronRight, TriangleAlert } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";

import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { jobPath } from "./jobDisplay";

export default function JobCatchUpModal({ items, onClose, onView }) {
  const anchorRef = useRef(null);
  const [host, setHost] = useState(null);
  const open = items.length > 0;

  useLayoutEffect(() => {
    if (!open) return;
    // Portal outside the header, but keep the school's CSS theme in scope.
    setHost(anchorRef.current?.closest('[data-tenant-branding-scope="true"]') || document.body);
  }, [open]);

  if (!open) return null;

  return (
    <>
      <span hidden ref={anchorRef} />
      {host && createPortal(
        <div data-job-catch-up="true">
          <Modal
            open
            title="Jobs finished while you were away"
            description={`${items.length} job update${items.length === 1 ? "" : "s"}`}
            onClose={onClose}
            closeOnOverlay={false}
            placement="bottom"
            className="max-w-lg"
            footer={<div className="flex justify-end pb-[env(safe-area-inset-bottom)]"><Button type="button" className="min-h-11 w-full sm:w-auto" onClick={onClose}>Close</Button></div>}
          >
            <ul className="divide-y divide-border rounded-xl border border-border">
              {items.map(({ key, copy, job, receipt }) => {
                const warning = copy.tone === "warning";
                const Icon = warning ? TriangleAlert : Check;
                return (
                  <li key={key} className="flex flex-wrap items-start gap-3 px-3 py-3 sm:px-4">
                    <span className={`grid h-8 w-8 shrink-0 place-items-center rounded-full ${warning ? "bg-warning/10 text-warning" : "bg-success/10 text-success"}`}>
                      <Icon aria-hidden="true" className="h-4 w-4" />
                    </span>
                    <div className="min-w-[10rem] flex-1">
                      <p className="break-words text-sm font-semibold text-text">{copy.title}</p>
                      <p className="mt-1 break-words text-xs text-text-muted">{copy.detail}</p>
                    </div>
                    <Link to={jobPath(job)} onClick={() => onView(receipt)} aria-label={`View job: ${copy.title}`} className="inline-flex min-h-11 items-center gap-1 rounded px-2 text-sm font-semibold text-primary hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary">
                      View job <ChevronRight aria-hidden="true" className="h-4 w-4" />
                    </Link>
                  </li>
                );
              })}
            </ul>
          </Modal>
        </div>,
        host,
      )}
    </>
  );
}
