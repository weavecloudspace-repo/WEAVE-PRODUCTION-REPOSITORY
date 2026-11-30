import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { cn } from "../../utils/cn";
import { isScrollbarPointer } from "./floatingMenuPosition";
import { useFloatingMenu } from "./useFloatingMenu";

function Dropdown({
  trigger,
  children,
  align = "right",
  className = "",
  open: openProp,
  onOpenChange,
  strategy = "fixed",
}) {
  const isControlled = openProp !== undefined;
  const [internalOpen, setInternalOpen] = useState(false);
  const open = isControlled ? openProp : internalOpen;
  const ref = useRef(null);
  const menuRef = useRef(null);
  const isFixed = strategy === "fixed";
  const triggerRef = useRef(null);
  const { host, placement } = useFloatingMenu({ anchorRef: triggerRef, panelRef: menuRef, open, enabled: isFixed, align });

  const setOpen = useCallback(
    (nextOrUpdater) => {
      if (!isControlled) {
        setInternalOpen((current) => {
          const next =
            typeof nextOrUpdater === "function"
              ? nextOrUpdater(current)
              : nextOrUpdater;
          onOpenChange?.(next);
          return next;
        });
        return;
      }

      const next =
        typeof nextOrUpdater === "function"
          ? nextOrUpdater(openProp)
          : nextOrUpdater;
      onOpenChange?.(next);
    },
    [isControlled, onOpenChange, openProp]
  );

  useEffect(() => {
    if (!open) return undefined;

    const handlePointerDown = (event) => {
      const scrollContainer = ref.current?.closest("[data-modal-scroll-container]");
      if (isScrollbarPointer(event, scrollContainer)) return;
      if (!ref.current?.contains(event.target) && !menuRef.current?.contains(event.target)) setOpen(false);
    };

    const handleEscape = (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      if (event.defaultPrevented) return;
      event.preventDefault();
      setOpen(false);
      triggerRef.current?.querySelector("button")?.focus({ preventScroll: true });
    };
    window.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleEscape);
    return () => {
      window.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open, setOpen]);

  const menu = open && (
    <div
      ref={menuRef}
      data-modal-popover={isFixed ? "true" : undefined}
      style={isFixed ? {
        ...placement,
        visibility: placement ? "visible" : "hidden",
        ...(placement?.maxWidth < 224 ? { minWidth: 0 } : {}),
      } : undefined}
      onClick={(event) => {
        if (isFixed) event.stopPropagation();
      }}
      className={cn(
        "min-w-56 max-w-[calc(100vw-1rem)] overflow-y-auto overscroll-contain rounded-2xl border border-border bg-surface p-2 shadow-premium animate-fadein [overflow-wrap:anywhere]",
        isFixed
          ? cn(
              host && host !== document.body ? "absolute z-[120]" : "fixed z-[80]",
              !className.split(/\s+/).some((token) => /^w-/.test(token)) && "w-max",
            )
          : cn("absolute z-40 mt-2", align === "right" ? "right-0" : "left-0"),
        className,
      )}
    >
      {children}
    </div>
  );

  return (
    <div ref={ref} className="relative min-w-0">
      <div ref={triggerRef} onClick={() => setOpen((current) => !current)}>{trigger}</div>
      {isFixed ? (host && open ? createPortal(menu, host) : null) : menu}
    </div>
  );
}

export default Dropdown;
