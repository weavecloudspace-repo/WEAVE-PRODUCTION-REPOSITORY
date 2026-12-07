import { useEffect, useRef } from "react";
import { MoreHorizontal } from "lucide-react";
import Button from "../../components/ui/Button";
import Dropdown from "../../components/ui/Dropdown";

export default function ReadinessRowMenu({ label, open, onOpenChange, actions }) {
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    // The shared floating menu is measured and positioned before it is visible.
    const frame = requestAnimationFrame(() =>
      menuRef.current?.querySelector('[role="menuitem"]')?.focus({ preventScroll: true }),
    );
    return () => cancelAnimationFrame(frame);
  }, [open]);

  const focusTrigger = () => triggerRef.current?.closest("button")?.focus({ preventScroll: true });

  return (
    <Dropdown
      strategy="fixed"
      align="right"
      open={open}
      onOpenChange={onOpenChange}
      trigger={
        <Button type="button" size="icon" variant="outline" className="h-11 w-11 shrink-0"
          aria-label={`Readiness actions for ${label}`} aria-haspopup="menu" aria-expanded={open}>
          <span ref={triggerRef}><MoreHorizontal className="h-5 w-5" aria-hidden="true" /></span>
        </Button>
      }
    >
      <div ref={menuRef} role="menu" aria-label={`Readiness actions for ${label}`}
        onKeyDown={(event) => {
          if (event.key === "Tab") {
            onOpenChange(false);
            focusTrigger();
            return;
          }
          if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          const choices = [...event.currentTarget.querySelectorAll('[role="menuitem"]')];
          const current = choices.indexOf(document.activeElement);
          const next = event.key === "Home" ? 0
            : event.key === "End" ? choices.length - 1
              : (current + (event.key === "ArrowDown" ? 1 : -1) + choices.length) % choices.length;
          choices[next]?.focus();
        }}>
        {actions.map(({ label: actionLabel, icon: Icon, warning, run }) => (
          <button key={actionLabel} type="button" role="menuitem" tabIndex={-1} aria-haspopup="dialog"
            className="flex min-h-11 w-full items-center gap-2 rounded-lg px-3 text-left text-sm font-medium text-text hover:bg-surface-muted focus-visible:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
            onClick={() => {
              onOpenChange(false);
              focusTrigger();
              run();
            }}>
            <Icon className={`h-4 w-4 shrink-0 ${warning ? "text-warning" : "text-text-muted"}`} aria-hidden="true" />
            {actionLabel}
          </button>
        ))}
      </div>
    </Dropdown>
  );
}
