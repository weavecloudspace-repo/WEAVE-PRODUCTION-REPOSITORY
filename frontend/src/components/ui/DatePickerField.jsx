import { useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CalendarDays, ChevronLeft, ChevronRight, Clock3 } from "lucide-react";
import { cn } from "../../utils/cn";
import { positionDatePopover } from "./datePopoverPosition";
import { addDays, addMonths, calendarDate, dateKey, formatTime, readDate } from "./datePickerValues";
import "./date-picker.css";

const dateSummary = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" });
const dayLabel = new Intl.DateTimeFormat(undefined, { dateStyle: "full", timeZone: "UTC" });
const monthLabel = new Intl.DateTimeFormat(undefined, { month: "long", timeZone: "UTC" });
const weekdayLabel = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: "UTC" });
const weekdays = Array.from({ length: 7 }, (_, index) => weekdayLabel.format(calendarDate(2024, 0, 7 + index)));
const hasDatePrecision = (value) => /^\d{4}-\d{2}-\d{2}/.test(value || "");

function todayKey() {
  const now = new Date();
  return dateKey(calendarDate(now.getFullYear(), now.getMonth(), now.getDate()));
}

export default function DatePickerField({
  id, type = "date", value, defaultValue = "", onChange, disabled, readOnly, required,
  name, form, min, max, step, className, placeholder, onInvalid, label,
  defaultTime = "09:00", "aria-label": ariaLabel, "aria-invalid": ariaInvalid,
  "aria-describedby": describedBy, ...triggerProps
}) {
  const [uncontrolled, setUncontrolled] = useState(defaultValue);
  const fieldValue = value === undefined ? uncontrolled : value;
  const [host, setHost] = useState(null);
  const [placement, setPlacement] = useState(null);
  const [active, setActive] = useState("");
  const [draftDate, setDraftDate] = useState("");
  const [yearInput, setYearInput] = useState(null);
  const [hour, setHour] = useState("");
  const [minute, setMinute] = useState("");
  const [invalid, setInvalid] = useState("");
  const [pickerError, setPickerError] = useState("");
  const trigger = useRef(null);
  const container = useRef(null);
  const popover = useRef(null);
  const focusDay = useRef(false);
  const timeOnly = type === "time";
  const withTime = type !== "date";
  const open = Boolean(host) && !disabled && !readOnly;
  const currentDate = timeOnly ? "" : fieldValue?.slice(0, 10);
  const currentTime = timeOnly ? fieldValue?.slice(0, 5) : fieldValue?.slice(11, 16);
  const parsed = readDate(currentDate);
  const lowerDate = hasDatePrecision(min) ? min.slice(0, 10) : "0001-01-01";
  const upperDate = hasDatePrecision(max) ? max.slice(0, 10) : "9999-12-31";
  const clampDate = (key) => key < lowerDate ? lowerDate : key > upperDate ? upperDate : key;
  const clampDay = (date) => {
    if (date.getUTCFullYear() < 1) return readDate(lowerDate);
    if (date.getUTCFullYear() > 9999) return readDate(upperDate);
    return readDate(clampDate(dateKey(date)));
  };
  const display = readDate(active);
  const monthStart = display && calendarDate(display.getUTCFullYear(), display.getUTCMonth());
  const popupId = `${id}-picker`;
  const today = todayKey();
  const summary = timeOnly ? currentTime : parsed && `${dateSummary.format(parsed)}${currentTime ? ` · ${currentTime}` : ""}`;

  const close = (restoreFocus = true) => {
    setHost(null);
    if (restoreFocus) trigger.current?.focus({ preventScroll: true });
  };

  useLayoutEffect(() => {
    if (!open) return undefined;
    const position = () => {
      if (!trigger.current || !popover.current) return;
      const rect = trigger.current.getBoundingClientRect();
      const viewport = window.visualViewport;
      const next = positionDatePopover(rect, { width: timeOnly ? 270 : 350, height: popover.current.scrollHeight + 2 }, {
        top: viewport?.offsetTop ?? 0, left: viewport?.offsetLeft ?? 0,
        width: viewport?.width ?? window.innerWidth, height: viewport?.height ?? window.innerHeight,
      });
      setPlacement((old) => old && Object.keys(next).every((key) => next[key] === old[key]) ? old : next);
    };
    const outside = (event) => {
      if (!container.current?.contains(event.target) && !popover.current?.contains(event.target)) {
        setHost(null);
      }
    };
    position();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(position);
    observer?.observe(popover.current);
    if (popover.current?.firstElementChild) observer?.observe(popover.current.firstElementChild);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("scroll", position, true);
    window.addEventListener("resize", position);
    window.visualViewport?.addEventListener("resize", position);
    window.visualViewport?.addEventListener("scroll", position);
    return () => {
      observer?.disconnect();
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("scroll", position, true);
      window.removeEventListener("resize", position);
      window.visualViewport?.removeEventListener("resize", position);
      window.visualViewport?.removeEventListener("scroll", position);
    };
  }, [open, timeOnly]);

  useLayoutEffect(() => {
    if (!open || !placement || !focusDay.current) return;
    focusDay.current = false;
    const target = timeOnly ? popover.current?.querySelector("input") :
      popover.current?.querySelector('[data-active-date="true"]');
    (target || popover.current)?.focus({ preventScroll: true });
    target?.scrollIntoView({ block: "nearest" });
  }, [open, placement, active, timeOnly]);

  const start = () => {
    if (open) return close();
    const [initialHour, initialMinute] = (currentTime || defaultTime).split(":");
    setHour(initialHour);
    setMinute(initialMinute);
    setActive(clampDate(parsed ? currentDate : today));
    setDraftDate(parsed ? currentDate : "");
    setYearInput(null);
    setPlacement(null);
    setPickerError("");
    focusDay.current = true;
    setHost(container.current?.closest('[data-modal-overlay="true"]') || document.body);
  };

  const commit = (next) => {
    if (value === undefined) setUncontrolled(next);
    setInvalid("");
    onChange?.({ target: { value: next, name, id, type } });
    close();
  };

  const moveTo = (date, focus = false) => {
    const key = dateKey(clampDay(date));
    if (focus && key !== active) focusDay.current = true;
    setActive(key);
  };

  const applyYear = (focus = false) => {
    const year = Number(yearInput);
    const next = year > 0 && display
      ? clampDay(addMonths(display, (year - display.getUTCFullYear()) * 12)) : display;
    if (next) {
      if (focus && dateKey(next) === active) {
        popover.current?.querySelector('[data-active-date="true"]')?.focus({ preventScroll: true });
      } else {
        moveTo(next, focus);
      }
    }
    setYearInput(null);
  };

  const dayKeyDown = (event, date) => {
    const offsets = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7,
      Home: -date.getUTCDay(), End: 6 - date.getUTCDay() };
    let next;
    if (event.key in offsets) next = addDays(date, offsets[event.key]);
    else if (event.key === "PageUp" || event.key === "PageDown") {
      next = addMonths(date, (event.shiftKey ? 12 : 1) * (event.key === "PageUp" ? -1 : 1));
    }
    if (!next) return;
    event.preventDefault();
    moveTo(next, true);
  };

  const commitTime = () => {
    const time = formatTime(hour, minute);
    const date = draftDate || active;
    const next = timeOnly ? time : `${date}T${time}`;
    if (!time || (!timeOnly && !readDate(date))) {
      setPickerError("Enter a valid time in 24-hour format.");
    } else if ((min && next < min) || (max && next > max)) {
      setPickerError("Choose a date and time within the allowed range.");
    } else {
      commit(next);
    }
  };

  const feedback = [describedBy, summary ? `${id}-picker-value` : null, invalid ? `${id}-picker-error` : null].filter(Boolean).join(" ");
  return (
    <div ref={container} data-weave-date-field="" className="relative min-w-0">
      <button {...triggerProps} ref={trigger} id={id} type="button" disabled={disabled || readOnly}
        aria-label={ariaLabel || (label ? undefined : "Choose date or time")}
        aria-haspopup="dialog" aria-expanded={open} aria-controls={open ? popupId : undefined}
        aria-describedby={feedback || undefined} aria-invalid={ariaInvalid || Boolean(invalid)}
        className={cn("weave-date-trigger input-base", className)} onClick={start}>
        <span id={`${id}-picker-value`} className={summary ? "" : "text-text-muted"}>
          {summary || placeholder || (timeOnly ? "Choose time" : withTime ? "Choose date and time" : "Choose date")}
        </span>
        {timeOnly ? <Clock3 size={18} aria-hidden="true" /> : <CalendarDays size={18} aria-hidden="true" />}
      </button>
      {/* This control only carries the unchanged form value and constraint semantics.
          It is not rendered or focusable and never opens the system picker. */}
      <input hidden tabIndex={-1} type={type} name={name} form={form} value={fieldValue ?? ""} min={min} max={max}
        step={step} required={required} disabled={disabled} readOnly={readOnly} onChange={() => {}}
        onInvalid={(event) => {
          event.preventDefault();
          onInvalid?.(event);
          setInvalid(event.currentTarget.validationMessage);
          const focused = document.activeElement?.closest("[data-weave-date-field]");
          if (!focused?.querySelector('[role="alert"]')) trigger.current?.focus();
        }} />
      {invalid && <p id={`${id}-picker-error`} role="alert" className="mt-1 text-xs text-error">{invalid}</p>}
      {open && createPortal(
        <div ref={popover} id={popupId} role="dialog" aria-label={label ? `${label} picker` : timeOnly ? "Time picker" : "Calendar"}
          data-modal-popover="true" tabIndex={-1} className="weave-date-picker"
          style={{ top: placement?.top ?? 0, left: placement?.left ?? 0, width: placement?.width,
            maxHeight: placement?.maxHeight, visibility: placement ? "visible" : "hidden" }}
          onClick={(event) => event.stopPropagation()}
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              event.stopPropagation();
              close();
            } else if (event.key === "Tab") {
              const items = [...popover.current.querySelectorAll("button:not(:disabled), input:not(:disabled)")]
                .filter((element) => element.tabIndex >= 0);
              if ((event.shiftKey && event.target === items[0]) || (!event.shiftKey && event.target === items.at(-1))) close();
            }
          }}>
          <div className="weave-date-content">
            {!timeOnly && display && (
              <>
                <div className="weave-date-heading">
                  <button type="button" aria-label="Previous month" disabled={monthStart <= readDate(lowerDate)}
                    onClick={() => moveTo(addMonths(display, -1))}><ChevronLeft size={17} /></button>
                  <span aria-live="polite">{monthLabel.format(display)}</span>
                  <input aria-label="Calendar year" inputMode="numeric" maxLength={4}
                    value={yearInput ?? String(display.getUTCFullYear())}
                    onChange={(event) => setYearInput(event.target.value.replace(/\D/g, ""))}
                    onBlur={() => applyYear()}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") { event.preventDefault(); applyYear(true); }
                    }} />
                  <button type="button" aria-label="Next month" disabled={addMonths(monthStart, 1) > readDate(upperDate)}
                    onClick={() => moveTo(addMonths(display, 1))}><ChevronRight size={17} /></button>
                </div>
                <div className="weave-date-grid" role="group" aria-label="Calendar days">
                  {weekdays.map((day) => <span aria-hidden="true" key={day}>{day}</span>)}
                  {Array.from({ length: 42 }, (_, index) => {
                    const date = addDays(monthStart, index - monthStart.getUTCDay());
                    const key = dateKey(date);
                    if (date.getUTCMonth() !== display.getUTCMonth()) return <span key={key} />;
                    return <button key={key} type="button" aria-label={dayLabel.format(date)}
                      aria-current={key === today ? "date" : undefined} aria-pressed={key === draftDate}
                      data-active-date={key === active} tabIndex={key === active ? 0 : -1}
                      disabled={key < lowerDate || key > upperDate} onKeyDown={(event) => dayKeyDown(event, date)}
                      onClick={() => {
                        if (!withTime) commit(key);
                        else { moveTo(date); setDraftDate(key); setPickerError(""); }
                      }}>{date.getUTCDate()}</button>;
                  })}
                </div>
              </>
            )}
            {withTime && (
              <div className="weave-date-time">
                <label>Hour<input aria-label="Hour (24-hour)" inputMode="numeric" maxLength={2} value={hour}
                  onChange={(event) => { setHour(event.target.value.replace(/\D/g, "")); setPickerError(""); }} /></label>
                <label>Minute<input inputMode="numeric" maxLength={2} value={minute}
                  onChange={(event) => { setMinute(event.target.value.replace(/\D/g, "")); setPickerError(""); }} /></label>
              </div>
            )}
            {pickerError && <p className="text-xs text-error" role="alert">{pickerError}</p>}
            <div className="weave-date-actions">
              {!required && fieldValue && <button type="button" onClick={() => commit("")}>Clear</button>}
              {!timeOnly && today >= lowerDate && today <= upperDate && <button type="button" onClick={() => {
                if (withTime) { moveTo(readDate(today)); setDraftDate(today); setPickerError(""); }
                else commit(today);
              }}>Today</button>}
              <button type="button" onClick={() => close()}>Close</button>
              {withTime && <button type="button" data-confirm="" onClick={commitTime}>Apply</button>}
            </div>
          </div>
        </div>, host,
      )}
    </div>
  );
}
