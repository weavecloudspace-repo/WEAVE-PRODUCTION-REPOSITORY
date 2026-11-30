import { useLayoutEffect, useState } from "react";
import { positionFloatingMenu } from "./floatingMenuPosition";

export function useFloatingMenu({ anchorRef, panelRef, open, enabled = true, align = "left", matchAnchor = false, maxHeight = Infinity }) {
  const [portal, setPortal] = useState(null);
  const [placement, setPlacement] = useState(null);
  const host = portal?.host ?? null;
  const isModalHost = portal?.isModalHost ?? false;

  // Escape clipped content while retaining the tenant's live CSS theme.
  // Only modal overlays establish a local positioning coordinate system.
  useLayoutEffect(() => {
    if (!enabled || !open || !anchorRef.current) return;
    const modal = anchorRef.current.closest('[data-modal-overlay="true"]');
    const scope = anchorRef.current.closest('[data-tenant-branding-scope="true"]');
    const nextHost = modal || scope || document.body;
    setPortal((previous) =>
      previous?.host === nextHost && previous.isModalHost === Boolean(modal)
        ? previous
        : { host: nextHost, isModalHost: Boolean(modal) },
    );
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
      const hostRect = isModalHost ? host.getBoundingClientRect() : { left: 0, top: 0 };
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
  }, [align, anchorRef, enabled, host, isModalHost, matchAnchor, maxHeight, open, panelRef]);

  return { host, isModalHost, placement };
}
