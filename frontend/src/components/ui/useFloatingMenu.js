import { useLayoutEffect, useState } from "react";
import { positionFloatingMenu } from "./floatingMenuPosition";

export function useFloatingMenu({ anchorRef, panelRef, open, enabled = true, align = "left", matchAnchor = false, maxHeight = Infinity }) {
  const [host, setHost] = useState(null);
  const [placement, setPlacement] = useState(null);

  // Resolve the nearest modal overlay, not the clipped modal panel itself.
  useLayoutEffect(() => {
    if (!enabled || !anchorRef.current) return;
    setHost(anchorRef.current.closest('[data-modal-overlay="true"]') || document.body);
  }, [anchorRef, enabled, open]);

  useLayoutEffect(() => {
    if (!open || !enabled || !host) return undefined;
    let frame = 0;
    const update = () => {
      const anchor = anchorRef.current;
      const panel = panelRef.current;
      if (!anchor || !panel) return;
      const rect = anchor.getBoundingClientRect();
      const visual = window.visualViewport;
      const viewport = {
        left: visual?.offsetLeft ?? 0,
        top: visual?.offsetTop ?? 0,
        width: visual?.width ?? window.innerWidth,
        height: visual?.height ?? window.innerHeight,
      };
      const list = panel.querySelector("[data-floating-options]");
      const naturalHeight = list
        ? panel.offsetHeight - list.offsetHeight + Math.min(list.scrollHeight, 256)
        : panel.scrollHeight + (panel.offsetHeight - panel.clientHeight);
      const next = positionFloatingMenu(rect, {
        width: matchAnchor ? rect.width : panel.offsetWidth,
        height: Math.min(maxHeight, naturalHeight),
      }, viewport, { align });
      const hostRect = host === document.body ? { left: 0, top: 0 } : host.getBoundingClientRect();
      const style = {
        left: next.left - hostRect.left,
        top: next.top - hostRect.top,
        maxHeight: Math.min(maxHeight, next.maxHeight),
        maxWidth: Math.max(0, viewport.width - 16),
        ...(matchAnchor ? { width: next.width } : {}),
      };
      setPlacement((previous) => previous && Object.keys(style).every((key) => previous[key] === style[key]) ? previous : style);
    };
    const schedule = () => {
      window.cancelAnimationFrame(frame);
      frame = window.requestAnimationFrame(update);
    };
    update();
    const observer = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    if (anchorRef.current) observer?.observe(anchorRef.current);
    if (panelRef.current) observer?.observe(panelRef.current);
    window.addEventListener("scroll", schedule, true);
    window.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("resize", schedule);
    window.visualViewport?.addEventListener("scroll", schedule);
    return () => {
      window.cancelAnimationFrame(frame);
      observer?.disconnect();
      window.removeEventListener("scroll", schedule, true);
      window.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("resize", schedule);
      window.visualViewport?.removeEventListener("scroll", schedule);
    };
  }, [align, anchorRef, enabled, host, matchAnchor, maxHeight, open, panelRef]);

  return { host, placement };
}
