import { useRef, useState } from "react";
import {
  clampScore,
  parseRangeEntry,
  rangeFromNumberEntry,
  resolveRangeDrag,
  startRangeDrag,
  updateRangeBound,
} from "./performanceRangeDrag.js";

function PerformanceRangeInput({ minimum, maximum, onChange, disabled = false }) {
  const min = clampScore(minimum);
  const max = clampScore(maximum);
  const trackRef = useRef(null);
  const minimumRef = useRef(null);
  const maximumRef = useRef(null);
  const dragRef = useRef(null);
  const [draft, setDraft] = useState(null);

  const updateBound = (handle, value) => {
    if (disabled) return;
    const next = updateRangeBound(handle, value, min, max);
    if (next.minimum !== min || next.maximum !== max) onChange(next);
  };

  const editNumber = (handle, raw) => {
    if (disabled) return;
    // Each keystroke is a new candidate, not an edit of the preceding prefix.
    const original = draft?.handle === handle ? draft.original : { minimum: min, maximum: max };
    setDraft({ handle, raw, original });
    const next = rangeFromNumberEntry(handle, raw, original);
    if (next.minimum !== min || next.maximum !== max) onChange(next);
  };

  const numberProps = (handle, value) => {
    const raw = draft?.handle === handle ? draft.raw : String(value);
    return {
      type: "number",
      inputMode: "numeric",
      min: 0,
      max: 100,
      step: 1,
      required: true,
      value: raw,
      disabled,
      "aria-invalid": raw !== "" && parseRangeEntry(raw) === null ? true : undefined,
      onChange: (event) => editNumber(handle, event.currentTarget.value),
      onBlur: () => setDraft((current) => current?.handle === handle ? null : current),
    };
  };

  const focusHandle = (handle) => {
    const input = handle === "minimum" ? minimumRef : maximumRef;
    input.current?.focus({ preventScroll: true });
  };

  const beginDrag = (event) => {
    if (disabled || !event.isPrimary || event.button !== 0 || dragRef.current) return;
    const { left, width } = trackRef.current.getBoundingClientRect();
    const drag = startRangeDrag(event.clientX - left, width, min, max);
    if (!drag) return;

    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = { ...drag, left, pointerId: event.pointerId };
    if (drag.handle) focusHandle(drag.handle);
    if (!drag.grabbedThumb) {
      const { handle, value } = resolveRangeDrag(drag, drag.x);
      updateBound(handle, value);
    }
  };

  const moveDrag = (event) => {
    const drag = dragRef.current;
    if (disabled || drag?.pointerId !== event.pointerId) return;
    const next = resolveRangeDrag(drag, event.clientX - drag.left);
    if (!next) return;
    if (!drag.handle) {
      // Commit to the first direction when two thumbs started together.
      drag.handle = next.handle;
      focusHandle(next.handle);
    }
    updateBound(next.handle, next.value);
  };

  const endDrag = (event) => {
    if (dragRef.current?.pointerId === event.pointerId) dragRef.current = null;
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-text-soft">Performance range</p>
          <p className="text-xs text-text-muted">Inclusive: {min}% through {max}%.</p>
        </div>
        <span className="rounded-full border border-border bg-surface-muted/40 px-3 py-1 text-xs font-semibold text-text">
          {min}% – {max}%
        </span>
      </div>

      <div className="relative grid h-8 items-center">
        <div aria-hidden="true" className="col-start-1 row-start-1 h-1.5 rounded-full bg-surface-muted" />
        <div ref={trackRef} className="pointer-events-none relative col-start-1 row-start-1 mx-2 h-1.5">
          <div
            aria-hidden="true"
            className="absolute h-full rounded-full bg-primary/60"
            style={{ left: `${min}%`, width: `${Math.max(0, max - min)}%` }}
          />
          {[
            { handle: "minimum", label: "Minimum", value: min, lower: 0, upper: max, ref: minimumRef },
            { handle: "maximum", label: "Maximum", value: max, lower: min, upper: 100, ref: maximumRef },
          ].map(({ handle, label, value, lower, upper, ref }) => (
            <div key={handle} className="absolute top-1/2 focus-within:z-10" style={{ left: `${value}%` }}>
              <input
                ref={ref}
                aria-label={`${label} performance percentage`}
                aria-valuetext={`${value}%`}
                type="range"
                min={lower}
                max={upper}
                step="1"
                value={value}
                disabled={disabled}
                onChange={(event) => updateBound(handle, event.target.value)}
                className="peer sr-only"
              />
              <span
                aria-hidden="true"
                className="absolute h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary peer-disabled:opacity-50 peer-focus-visible:ring-2 peer-focus-visible:ring-primary peer-focus-visible:ring-offset-2"
              />
            </div>
          ))}
        </div>
        <div
          aria-hidden="true"
          className={`absolute inset-x-0 -inset-y-1.5 ${disabled ? "pointer-events-none" : "touch-none select-none cursor-ew-resize"}`}
          onPointerDown={beginDrag}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
          onLostPointerCapture={endDrag}
        />
      </div>

      <div className="grid grid-cols-2 gap-3">
        <label className="block">
          <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-text-muted">
            Minimum %
          </span>
          <input className="input-base" {...numberProps("minimum", min)} />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-text-muted">
            Maximum %
          </span>
          <input className="input-base" {...numberProps("maximum", max)} />
        </label>
      </div>
    </div>
  );
}

export default PerformanceRangeInput;
