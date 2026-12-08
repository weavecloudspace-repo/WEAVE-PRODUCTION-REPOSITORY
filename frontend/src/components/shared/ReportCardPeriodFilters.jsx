import { useEffect, useMemo } from "react";
import SearchableSelect from "../ui/SearchableSelect";

function uniqueOptions(cards, idKey, labelKey) {
  const seen = new Set();
  return (cards || []).reduce((options, card) => {
    const value = card?.[idKey];
    if (!value || seen.has(value)) return options;
    seen.add(value);
    options.push({ value, label: card?.[labelKey] || "Unknown" });
    return options;
  }, []);
}

function ReportCardPeriodFilters({
  cards,
  sessionId,
  termId,
  onSessionChange,
  onTermChange,
}) {
  const sessions = useMemo(
    () => uniqueOptions(cards, "academic_session_id", "academic_session_name"),
    [cards],
  );
  const terms = useMemo(
    () =>
      uniqueOptions(
        (cards || []).filter(
          (card) => !sessionId || card.academic_session_id === sessionId,
        ),
        "academic_term_id",
        "academic_term_name",
      ),
    [cards, sessionId],
  );

  useEffect(() => {
    if (termId && !terms.some((term) => term.value === termId)) {
      onTermChange("");
    }
  }, [onTermChange, termId, terms]);

  return (
    <div className="grid gap-3 sm:grid-cols-2">
      <SearchableSelect
        label="Academic session"
        value={sessionId}
        onChange={(value) => {
          onSessionChange(value);
          onTermChange("");
        }}
        options={[{ value: "", label: "All sessions" }, ...sessions]}
        searchPlaceholder="Search sessions"
      />
      <SearchableSelect
        label="Academic term"
        value={termId}
        onChange={onTermChange}
        options={[{ value: "", label: "All terms" }, ...terms]}
        searchPlaceholder="Search terms"
      />
    </div>
  );
}

export default ReportCardPeriodFilters;
