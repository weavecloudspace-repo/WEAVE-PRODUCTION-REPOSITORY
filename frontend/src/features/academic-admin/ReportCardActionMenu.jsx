import { useEffect, useId, useRef, useState } from "react";
import { CheckCircle2, Eye, FilePenLine, MoreHorizontal, RotateCcw } from "lucide-react";

import Button from "../../components/ui/Button";
import Dropdown from "../../components/ui/Dropdown";
import { reportCardActionOptions, reportCardMenuFocusIndex } from "./reportCardActionOptions.js";

const icons = { preview: Eye, editComment: FilePenLine, publish: CheckCircle2, revise: RotateCcw };
const enabledItems = '[role="menuitem"]:not([disabled])';

export default function ReportCardActionMenu({
  studentLabel,
  status,
  outdated,
  superseded,
  hasRevisionDraft,
  busy,
  onPreview,
  onEditComment,
  onPublish,
  onRevise,
}) {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const focusLast = useRef(false);
  const options = reportCardActionOptions(status, { outdated, superseded, hasRevisionDraft, busy });
  const callbacks = { preview: onPreview, editComment: onEditComment, publish: onPublish, revise: onRevise };

  useEffect(() => {
    if (!open) return undefined;
    const frame = window.requestAnimationFrame(() => {
      const items = panelRef.current?.querySelectorAll(enabledItems);
      const item = focusLast.current ? items?.[items.length - 1] : items?.[0];
      item?.focus({ preventScroll: true });
      focusLast.current = false;
    });
    return () => window.cancelAnimationFrame(frame);
  }, [open]);

  const closeAndFocus = () => {
    setOpen(false);
    triggerRef.current?.closest("button")?.focus({ preventScroll: true });
  };

  const handleMenuKey = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      closeAndFocus();
      return;
    }
    if (event.key === "Tab") {
      closeAndFocus();
      return;
    }
    const choices = [...event.currentTarget.querySelectorAll(enabledItems)];
    const next = reportCardMenuFocusIndex(event.key, choices.indexOf(document.activeElement), choices.length);
    if (next === null) return;
    event.preventDefault();
    choices[next]?.focus();
  };

  return (
    <Dropdown
      strategy="fixed"
      align="right"
      open={open}
      onOpenChange={setOpen}
      trigger={
        <Button
          type="button"
          variant="outline"
          size="icon"
          className="h-9 w-9 min-h-9 shrink-0 rounded-xl"
          aria-label={`Report actions for ${studentLabel}`}
          aria-haspopup="menu"
          aria-expanded={open}
          aria-controls={open ? menuId : undefined}
          onKeyDown={(event) => {
            if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
            event.preventDefault();
            if (open) {
              const items = panelRef.current?.querySelectorAll(enabledItems);
              const item = event.key === "ArrowUp" ? items?.[items.length - 1] : items?.[0];
              item?.focus();
              return;
            }
            focusLast.current = event.key === "ArrowUp";
            setOpen(true);
          }}
        >
          <span ref={triggerRef}><MoreHorizontal className="h-5 w-5" aria-hidden="true" /></span>
        </Button>
      }
    >
      <div ref={panelRef} id={menuId} role="menu" aria-label={`Report actions for ${studentLabel}`} onKeyDown={handleMenuKey}>
        {options.map(({ key, label, disabled }) => {
          const Icon = icons[key];
          return (
            <button
              key={key}
              type="button"
              role="menuitem"
              tabIndex={-1}
              disabled={disabled}
              onClick={() => {
                closeAndFocus();
                callbacks[key]();
              }}
              className="flex min-h-11 w-full items-center gap-3 rounded-xl px-3 text-left text-sm font-medium text-text transition hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline-2 focus-visible:outline-primary disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Icon className="h-4 w-4 shrink-0 text-text-muted" aria-hidden="true" />
              {label}
            </button>
          );
        })}
        {status === "published" && !superseded && hasRevisionDraft ? (
          <p role="presentation" className="border-t border-border/60 px-3 py-2 text-xs font-semibold text-text-muted">
            Revision draft exists
          </p>
        ) : null}
      </div>
    </Dropdown>
  );
}
