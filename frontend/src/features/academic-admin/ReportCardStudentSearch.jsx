import { Search, X } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";

const LIMIT = 10;

export default function ReportCardStudentSearch({ classId, sessionId, termId, student, onSelect, disabled }) {
  const id = useId();
  const input = useRef(null);
  const [query, setQuery] = useState("");
  const [focused, setFocused] = useState(false);
  const [highlight, setHighlight] = useState(-1);
  const [response, setResponse] = useState(null);
  const search = query.trim();
  const ready = Boolean(classId && sessionId && termId);
  const results = response?.search === search ? response : null;
  const matches = results?.items ?? [];
  const open = focused && !student && Boolean(search) && ready && !disabled;

  useEffect(() => {
    if (!ready || !search || student || disabled) return undefined;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const data = await reportCardService.getClassOverview({
          class_id: classId,
          academic_session_id: sessionId,
          academic_term_id: termId,
          search,
          limit: LIMIT,
        }, { signal: controller.signal });
        if (!controller.signal.aborted) {
          setResponse({ search, items: data.items || [], total: data.total || 0 });
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setResponse({ search, error: getErrorMessage(error, "Could not search for students. Try again.") });
        }
      }
    }, 250);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [classId, ready, search, sessionId, student, termId, disabled]);

  const changeQuery = (value) => {
    if (value.trim() !== search) setResponse(null);
    if (student) onSelect(null);
    setQuery(value);
    setHighlight(-1);
  };

  const choose = (match) => {
    setQuery("");
    setHighlight(-1);
    setResponse(null);
    onSelect(match);
  };

  const handleKeyDown = (event) => {
    if (event.key === "Escape" && open) {
      event.preventDefault();
      setFocused(false);
      setHighlight(-1);
      return;
    }
    if (!search || !matches.length) return;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      setFocused(true);
      const step = event.key === "ArrowDown" ? 1 : -1;
      setHighlight((current) => (current < 0 ? (step > 0 ? 0 : matches.length - 1) : (current + step + matches.length) % matches.length));
    } else if (event.key === "Enter" && open && matches[highlight]) {
      event.preventDefault();
      choose(matches[highlight]);
    }
  };

  return (
    <div className="relative space-y-1.5">
      <label htmlFor={id} className="block text-sm font-semibold text-text-soft">Find student</label>
      <div className="relative">
        <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
        <input
          ref={input}
          id={id}
          type="text"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={open && matches.length > 0}
          aria-controls={open && matches.length > 0 ? `${id}-matches` : undefined}
          aria-activedescendant={open && matches[highlight] ? `${id}-option-${highlight}` : undefined}
          disabled={disabled || !ready}
          autoComplete="off"
          maxLength={120}
          placeholder="Name or admission number"
          value={student ? [student.student_name, student.admission_number].filter(Boolean).join(" · ") : query}
          onChange={(event) => {
            setFocused(true);
            changeQuery(event.target.value);
          }}
          onFocus={() => setFocused(true)}
          onBlur={() => { setFocused(false); setHighlight(-1); }}
          onKeyDown={handleKeyDown}
          className="input-base pl-10 pr-10"
        />
        {student || query ? (
          <button type="button" aria-label="Clear student search" disabled={disabled}
            onClick={() => { changeQuery(""); input.current?.focus(); }}
            className="absolute right-1 top-1/2 grid h-9 w-9 -translate-y-1/2 place-items-center rounded-lg text-text-muted hover:bg-surface-muted hover:text-text">
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        ) : null}
      </div>
      {open ? (
        <div className="absolute inset-x-0 top-full z-20 mt-1 overflow-hidden rounded-xl border border-border bg-surface shadow-premium">
          {!results ? <p role="status" className="px-3 py-3 text-sm text-text-muted">Searching…</p> : null}
          {results?.error ? <p role="alert" className="px-3 py-3 text-sm text-error">{results.error}</p> : null}
          {results && !results.error && matches.length === 0 ? (
            <p role="status" className="px-3 py-3 text-sm text-text-muted">No matching students in this class.</p>
          ) : null}
          {matches.length > 0 ? (
            <ul id={`${id}-matches`} role="listbox" aria-label="Matching students" className="max-h-64 overflow-y-auto overscroll-contain p-1">
              {matches.map((match, index) => (
                <li key={match.student_id} id={`${id}-option-${index}`} role="option" aria-selected={highlight === index}
                  onMouseDown={(event) => event.preventDefault()} onClick={() => choose(match)}
                  className={`flex min-h-11 cursor-pointer items-center justify-between gap-2 rounded-lg px-3 py-2 text-sm hover:bg-surface-muted ${highlight === index ? "bg-primary-soft" : ""}`}>
                  <span className="min-w-0 break-words font-medium text-text">{match.student_name || match.admission_number}</span>
                  {match.admission_number ? <span className="shrink-0 text-xs text-text-muted">{match.admission_number}</span> : null}
                </li>
              ))}
            </ul>
          ) : null}
          {results?.total > LIMIT ? <p className="border-t border-border px-3 py-2 text-xs text-text-muted">Showing {matches.length} of {results.total}. Type more to narrow the search.</p> : null}
        </div>
      ) : null}
    </div>
  );
}
