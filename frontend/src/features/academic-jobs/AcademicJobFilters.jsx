import { useEffect, useState } from "react";

import SearchableSelect from "../../components/ui/SearchableSelect";
import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { loadAcademicResultPeriods, termsForSession } from "../academic-admin/academicResultPeriods";

const PAGE_SIZE = 100;
const statuses = [
  { id: "queued", name: "Queued" },
  { id: "running", name: "Running" },
  { id: "completed", name: "Completed" },
  { id: "failed", name: "Failed" },
  { id: "cancelled", name: "Cancelled" },
];

async function loadClasses() {
  const classes = [];
  for (let skip = 0; ; skip += PAGE_SIZE) {
    const { items, total } = await classService.getClasses({ includeArchived: true, skip, limit: PAGE_SIZE });
    classes.push(...items);
    if (items.length < PAGE_SIZE || classes.length >= total) return classes;
  }
}

function Picker({ label, all, value, onChange, options, searchPlaceholder, disabled = false }) {
  return (
    <SearchableSelect
      label={label}
      value={value}
      options={[{ value: "", label: all }, ...options]}
      placeholder={all}
      disabled={disabled}
      onChange={onChange}
      searchable={Boolean(searchPlaceholder)}
      searchPlaceholder={searchPlaceholder}
      buttonClassName="min-h-11 rounded-lg border-border bg-surface-muted/40 px-4 py-2 text-sm font-medium text-text hover:border-primary/40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
    />
  );
}

export default function AcademicJobFilters({ filters, onChange }) {
  const [filtersData, setFiltersData] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.allSettled([loadClasses(), loadAcademicResultPeriods(academicService)]).then(([classes, periods]) => {
      if (!active) return;
      setFiltersData({
        classes: classes.status === "fulfilled" ? classes.value : [],
        sessions: periods.status === "fulfilled" ? periods.value.sessions : [],
        terms: periods.status === "fulfilled" ? periods.value.terms : [],
        unavailable: classes.status === "rejected" || periods.status === "rejected",
      });
    });
    return () => { active = false; };
  }, []);

  const classes = (filtersData?.classes || []).map((group) => ({
    value: group.id,
    label: group.display_name || [group.academic_level_name, group.arm_label || group.arm].filter(Boolean).join(" ") || "Unnamed class",
  }));
  const sessions = filtersData?.sessions || [];
  const terms = filtersData?.terms || [];
  const periods = sessions.flatMap(({ id, name }) => [
    { value: `session:${id}`, label: `All terms · ${name}` },
    ...termsForSession(terms, id).map((term) => ({
      value: `term:${term.id}`,
      label: `${term.display_name || term.name?.replaceAll("_", " ") || "Term"} · ${name}`,
    })),
  ]);
  const periodValue = filters.academic_term_id ? `term:${filters.academic_term_id}` :
    filters.academic_session_id ? `session:${filters.academic_session_id}` : "";

  function setPeriod(value) {
    const [scope, id] = value.split(":");
    const term = scope === "term" ? terms.find((item) => item.id === id) : null;
    onChange({
      ...filters,
      academic_session_id: term?.academic_session_id || (scope === "session" ? id : ""),
      academic_term_id: term?.id || "",
    });
  }

  return (
    <div className="space-y-2">
      <div className="grid max-w-3xl grid-cols-1 gap-3 min-[400px]:grid-cols-2 sm:grid-cols-3" aria-label="Filter job list" role="group">
        <Picker label="Class" all="All classes" searchPlaceholder="Find a class" value={filters.class_id} disabled={!classes.length} onChange={(class_id) => onChange({ ...filters, class_id })} options={classes} />
        <Picker label="Academic period" all="All periods" searchPlaceholder="Find a session or term" value={periodValue} disabled={!periods.length} onChange={setPeriod} options={periods} />
        <Picker label="Status" all="All statuses" value={filters.status} onChange={(status) => onChange({ ...filters, status })} options={statuses.map(({ id, name }) => ({ value: id, label: name }))} />
      </div>
      {filtersData?.unavailable ? <p className="text-xs text-text-muted">Some filters couldn’t be loaded. You can still view jobs.</p> : null}
    </div>
  );
}
