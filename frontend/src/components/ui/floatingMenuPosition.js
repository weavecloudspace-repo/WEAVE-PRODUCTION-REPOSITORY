// Coordinates are viewport-relative; modal portals convert them to overlay-local
// coordinates because backdrop-filter establishes a containing block.
export function positionFloatingMenu(anchor, menu, viewport, { align = "left", margin = 8, gap = 8, minUsableHeight = 120 } = {}) {
  const left = viewport.left + margin;
  const right = viewport.left + viewport.width - margin;
  const top = viewport.top + margin;
  const bottom = viewport.top + viewport.height - margin;
  const availableWidth = Math.max(0, right - left);
  const availableHeight = Math.max(0, bottom - top);
  const width = Math.min(menu.width, availableWidth);
  const above = Math.max(0, Math.min(bottom, anchor.top - gap) - top);
  const below = Math.max(0, bottom - Math.max(top, anchor.bottom + gap));
  const shouldOpenUp = below < menu.height && above > below;
  const available = shouldOpenUp ? above : below;
  const float = available < Math.min(menu.height, minUsableHeight);
  const maxHeight = float ? availableHeight : available;
  const height = Math.min(menu.height, maxHeight);
  const desiredTop = float
    ? top + (availableHeight - height) / 2
    : shouldOpenUp ? anchor.top - gap - height : anchor.bottom + gap;
  const desiredLeft = align === "right" ? anchor.right - width : anchor.left;
  return {
    left: Math.max(left, Math.min(desiredLeft, right - width)),
    top: Math.max(top, Math.min(desiredTop, bottom - height)),
    width,
    maxHeight,
  };
}

// Native scrollbar pointer events can target the scroll container rather than
// the thumb. Do not treat that interaction as an outside click.
export function isScrollbarPointer(event, element) {
  if (!element || event.target !== element) return false;
  const rect = element.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const vertical = element.scrollHeight > element.clientHeight
    && (x < element.clientLeft || x >= element.clientLeft + element.clientWidth);
  const horizontal = element.scrollWidth > element.clientWidth
    && y >= element.clientTop + element.clientHeight;
  return vertical || horizontal;
}
