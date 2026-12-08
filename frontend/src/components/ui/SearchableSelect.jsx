import { Check, ChevronDown, Search, X } from "lucide-react";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";

import { cn } from "../../utils/cn";
import { isScrollbarPointer } from "./floatingMenuPosition";
import { useFloatingMenu } from "./useFloatingMenu";

const optionText = (option) =>
  [
    option?.label,
    option?.description,
    Array.isArray(option?.keywords)
      ? option.keywords.join(" ")
      : option?.keywords,
  ]
    .filter(Boolean)
    .join(" ")
    .toLowerCase();

function useMobileViewport() {
  const [mobile, setMobile] = useState(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(max-width: 767px)").matches
      : false,
  );

  useEffect(() => {
    const query = window.matchMedia("(max-width: 767px)");
    const update = () => setMobile(query.matches);
    update();
    if (query.addEventListener) query.addEventListener("change", update);
    else query.addListener?.(update);
    return () => {
      if (query.removeEventListener) query.removeEventListener("change", update);
      else query.removeListener?.(update);
    };
  }, []);

  return mobile;
}

function SearchableSelect({
  id: fieldId,
  label,
  ariaLabel,
  value = "",
  onChange,
  options = [],
  placeholder = "Select an option",
  searchPlaceholder = "Type to search",
  emptyMessage = "No matching options",
  disabled = false,
  required = false,
  validateRequired = false,
  searchable = true,
  clearable = false,
  error,
  helperText,
  className = "",
  buttonClassName = "",
  name,
}) {
  const id = useId();
  const containerRef = useRef(null);
  const searchRef = useRef(null);
  const triggerRef = useRef(null);
  const panelRef = useRef(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [invalid, setInvalid] = useState(false);
  const openingDirection = useRef(1);
  const typed = useRef({ text: "", time: 0 });
  const mobile = useMobileViewport();
  const { host, isModalHost, placement } = useFloatingMenu({
    anchorRef: triggerRef, panelRef, open, matchAnchor: true, maxHeight: 320,
  });

  const normalizedValue = String(value ?? "");
  const selected = useMemo(
    () => options.find((option) => String(option.value) === normalizedValue) || null,
    [normalizedValue, options],
  );
  const filteredOptions = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    if (!normalizedQuery) return options;
    return options.filter((option) => optionText(option).includes(normalizedQuery));
  }, [options, query]);

  const missingValue = required && (!selected || selected.disabled || !normalizedValue);
  const feedback = error || (invalid && missingValue ? "Please select an option." : null);
  const accessibleName = ariaLabel || label || (!fieldId ? placeholder : undefined);
  const enabledOptions = () => Array.from(panelRef.current?.querySelectorAll('[role="option"]:not(:disabled)') || []);

  useEffect(() => {
    if (disabled && open) setOpen(false);
  }, [disabled, open]);

  useEffect(() => {
    if (!open) {
      setQuery("");
      return undefined;
    }

    if (!host) return undefined;
    const frame = window.requestAnimationFrame(() => {
      const list = Array.from(panelRef.current?.querySelectorAll('[role="option"]:not(:disabled)') || []);
      const target = searchRef.current || list.find((option) => option.getAttribute("aria-selected") === "true")
        || list.at(openingDirection.current < 0 ? -1 : 0) || panelRef.current;
      target?.focus({ preventScroll: true });
      if (target?.getAttribute("role") === "option") target.scrollIntoView({ block: "nearest" });
    });
    const closeOnOutsideClick = (event) => {
      if (mobile) return;
      const scrollContainer = containerRef.current?.closest("[data-modal-scroll-container]");
      if (isScrollbarPointer(event, scrollContainer)) return;
      if (!containerRef.current?.contains(event.target) && !panelRef.current?.contains(event.target)) setOpen(false);
    };

    document.addEventListener("pointerdown", closeOnOutsideClick);
    return () => {
      window.cancelAnimationFrame(frame);
      document.removeEventListener("pointerdown", closeOnOutsideClick);
    };
  }, [host, mobile, open, searchable]);

  const close = () => {
    setOpen(false);
    triggerRef.current?.focus({ preventScroll: true });
  };

  const handlePanelKeys = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close();
      return;
    }
    if (event.key === "Tab") {
      // A portaled option is not beside its field in DOM order. Restore the
      // trigger before the browser's native tab action advances to a field.
      close();
      return;
    }
    const options = enabledOptions();
    if (!options.length) return;
    const current = options.indexOf(document.activeElement);
    let next;
    if (event.key === "ArrowDown") next = options[Math.min(current + 1, options.length - 1)];
    if (event.key === "ArrowUp") next = options[current < 0 ? options.length - 1 : Math.max(current - 1, 0)];
    if (event.target !== searchRef.current) {
      if (event.key === "Home") next = options[0];
      if (event.key === "End") next = options.at(-1);
      if (event.key.length === 1 && event.key !== " " && !event.ctrlKey && !event.altKey && !event.metaKey) {
        const now = event.timeStamp;
        const key = event.key.toLocaleLowerCase();
        const prefix = (now - typed.current.time > 600 ? "" : typed.current.text) + key;
        typed.current = { text: prefix, time: now };
        const items = [...options.slice(current + 1), ...options.slice(0, current + 1)];
        const match = (text) => items.find((option) => option.textContent.trim().toLocaleLowerCase().startsWith(text));
        next = match(prefix) || (prefix.length > 1 && prefix.split("").every((char) => char === key) ? match(key) : undefined);
      }
    }
    if (next) {
      event.preventDefault();
      next.focus({ preventScroll: true });
      next.scrollIntoView({ block: "nearest" });
    }
  };

  const selectOption = (option) => {
    if (option.disabled) return;
    onChange?.(String(option.value));
    setInvalid(false);
    setOpen(false);
    setQuery("");
    triggerRef.current?.focus({ preventScroll: true });
  };

  const panel = (
    <div
      ref={panelRef}
      data-modal-popover="true"
      data-select-panel={`${id}-listbox`}
      tabIndex={-1}
      onKeyDown={handlePanelKeys}
      onClick={(event) => event.stopPropagation()}
      style={mobile ? undefined : { ...placement, visibility: placement ? "visible" : "hidden" }}
      className={cn(
        "flex min-h-0 flex-col overflow-hidden border border-border bg-surface shadow-xl",
        isModalHost ? "absolute" : "fixed",
        mobile
          ? "inset-x-3 bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-[120] max-h-[min(72dvh,calc(100%_-_1.5rem))] rounded-[1.4rem]"
          : "z-[120] max-h-80 rounded-2xl",
      )}
    >
      <div className="flex shrink-0 items-center justify-between border-b border-border px-3 py-3 md:hidden">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-text">{accessibleName || placeholder}</p>
          <p className="mt-0.5 text-xs text-text-muted">{searchable ? "Search and choose one option" : "Choose one option"}</p>
        </div>
        <button
          type="button"
          onClick={() => {
            setOpen(false);
            triggerRef.current?.focus({ preventScroll: true });
          }}
          className="grid h-9 w-9 shrink-0 place-items-center rounded-xl text-text-muted transition hover:bg-surface-muted hover:text-text"
          aria-label="Close options"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {searchable ? (
        <div className="shrink-0 border-b border-border p-3">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-faint" />
            <input
              ref={searchRef}
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={searchPlaceholder}
              className="input-base pl-10"
              aria-label={searchPlaceholder}
            />
          </div>
        </div>
      ) : null}

      <div id={`${id}-listbox`} data-floating-options="true" role="listbox" aria-label={accessibleName || placeholder} className="min-h-0 max-h-[52dvh] overflow-y-auto overscroll-contain p-2 md:max-h-64">
        {filteredOptions.length ? (
          filteredOptions.map((option) => {
            const isSelected = String(option.value) === normalizedValue;
            return (
              <button
                key={String(option.value)}
                type="button"
                role="option"
                tabIndex={-1}
                aria-selected={isSelected}
                disabled={option.disabled}
                onClick={() => selectOption(option)}
                className={cn(
                  "flex min-h-11 w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary focus-visible:-outline-offset-2",
                  isSelected
                    ? "bg-primary-soft text-primary"
                    : "text-text-soft hover:bg-surface-muted hover:text-text",
                  option.disabled && "cursor-not-allowed opacity-45",
                )}
              >
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold">
                    {option.label}
                  </span>
                  {option.description ? (
                    <span className="mt-0.5 block truncate text-xs text-text-muted">
                      {option.description}
                    </span>
                  ) : null}
                </span>
                {isSelected ? <Check className="h-4 w-4 shrink-0" /> : null}
              </button>
            );
          })
        ) : (
          <div role="status" className="px-3 py-8 text-center">
            <Search className="mx-auto h-5 w-5 text-text-faint" />
            <p className="mt-2 text-sm font-medium text-text-muted">{emptyMessage}</p>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className={cn("block min-w-0", className)} ref={containerRef}>
      {label ? (
        <span className="mb-1.5 block text-sm font-semibold text-text-soft">
          {label}
        </span>
      ) : null}
      <div className="relative">
        <button
          type="button"
          className={cn(
            "input-base flex min-h-11 items-center justify-between gap-3 text-left",
            clearable && selected && "pr-16",
            !selected && "text-text-muted",
            disabled && "cursor-not-allowed opacity-60",
            buttonClassName,
          )}
          disabled={disabled}
          ref={triggerRef}
          role="combobox"
          id={fieldId || `${id}-trigger`}
          aria-label={accessibleName}
          aria-expanded={open}
          aria-controls={open ? `${id}-listbox` : undefined}
          aria-invalid={feedback ? true : undefined}
          aria-describedby={feedback ? `${id}-error` : helperText ? `${id}-hint` : undefined}
          aria-haspopup="listbox"
          aria-required={required}
          onClick={() => {
            openingDirection.current = 1;
            setOpen((current) => !current);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape" && open) {
              event.preventDefault();
              event.stopPropagation();
              close();
            } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              openingDirection.current = event.key === "ArrowDown" ? 1 : -1;
              setOpen(true);
            }
          }}
        >
          <span className="min-w-0 flex-1 truncate">
            {selected?.label || placeholder}
          </span>
          <ChevronDown
            className={cn("h-4 w-4 shrink-0 text-text-faint transition", open && "rotate-180")}
          />
        </button>
        {clearable && selected && !disabled ? (
          <button
            type="button"
            aria-label="Clear selection"
            onClick={() => onChange?.("")}
            className="absolute right-8 top-1/2 grid h-7 w-7 -translate-y-1/2 place-items-center rounded-lg text-text-faint transition hover:bg-surface-muted hover:text-text"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>

      {name && !disabled ? <input type="hidden" name={name} value={normalizedValue} /> : null}
      {validateRequired && required ? (
        <input
          type="text"
          tabIndex={-1}
          aria-hidden="true"
          data-select-validation="true"
          className="sr-only"
          required
          disabled={disabled}
          value={missingValue ? "" : normalizedValue}
          onChange={() => {}}
          onInvalid={(event) => {
            event.preventDefault();
            setInvalid(true);
            const form = event.currentTarget.form;
            if (!form || Array.from(form.elements).find((field) => field.willValidate && !field.validity.valid) === event.currentTarget) {
              triggerRef.current?.focus();
            }
          }}
        />
      ) : null}
      {helperText && !feedback ? (
        <span id={`${id}-hint`} className="mt-1 block text-xs text-text-muted">{helperText}</span>
      ) : null}
      {feedback ? <span id={`${id}-error`} role="alert" className="mt-1 block text-xs text-error">{feedback}</span> : null}

      {open && host
        ? createPortal(
            <>
              {mobile && (
                <button
                  type="button"
                  aria-label="Close options"
                  tabIndex={-1}
                  onKeyDown={handlePanelKeys}
                  className={cn("inset-0 z-[110] bg-slate-950/45 backdrop-blur-[1px]", isModalHost ? "absolute" : "fixed")}
                  onClick={(event) => {
                    event.stopPropagation();
                    setOpen(false);
                    triggerRef.current?.focus({ preventScroll: true });
                  }}
                />
              )}
              {panel}
            </>,
            host,
          )
        : null}
    </div>
  );
}

export default SearchableSelect;
