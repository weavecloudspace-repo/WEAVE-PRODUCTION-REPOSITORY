import { useEffect, useState } from "react";

import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { loadAcademicResultPeriods, termsForSession } from "../academic-admin/academicResultPeriods";

const PAGE_SIZE = 100;
const statuses = [
  { id: "queued", name: "Queued" },
  { id: "running", name: "Running" },
  { id: "completed", name: "Completed" },
  { id: "failed", name: "Failed" },
];

async function loadClasses() {
  const classes = [];
  for (let skip = 0; ; skip += PAGE_SIZE) {
    const { items, total } = await classService.getClasses({ includeArchived: true, skip, limit: PAGE_SIZE });
    classes.push(...items);
    if (items.length < PAGE_SIZE || classes.length >= total) return classes;
  }
}

function Picker({ label, all, value, onChange, options, disabled = false }) {
  return (
    <label className="min-w-0 space-y-1 text-sm font-medium text-text">
      <span className="block">{label}</span>
      <select value={value || ""} disabled={disabled} onChange={(event) => onChange(event.target.value)} className="input-base w-full">
        <option value="">{all}</option>
        {options.map(({ id, name }) => <option value={id} key={id}>{name}</option>)}
      </select>
    </label>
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
    id: group.id,
    name: group.display_name || [group.academic_level_name, group.arm_label || group.arm].filter(Boolean).join(" ") || "Unnamed class",
  }));
  const terms = termsForSession(filtersData?.terms || [], filters.academic_session_id).map((term) => ({
    id: term.id, name: term.display_name || term.name?.replaceAll("_", " ") || "Term",
  }));

  return (
    <div className="rounded-2xl border border-border bg-surface p-3">
      <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        <Picker label="Class" all="All classes" value={filters.class_id} disabled={!classes.length} onChange={(class_id) => onChange({ ...filters, class_id })} options={classes} />
        <Picker label="Session" all="All sessions" value={filters.academic_session_id} disabled={!filtersData?.sessions.length} onChange={(academic_session_id) => onChange({ ...filters, academic_session_id, academic_term_id: "" })} options={filtersData?.sessions || []} />
        <Picker label="Term" all={filters.academic_session_id ? "All terms" : "Select session first"} value={filters.academic_term_id} disabled={!terms.length} onChange={(academic_term_id) => onChange({ ...filters, academic_term_id })} options={terms} />
        <Picker label="Status" all="All statuses" value={filters.status} onChange={(status) => onChange({ ...filters, status })} options={statuses} />
      </div>
      {filtersData?.unavailable ? <p className="mt-2 text-xs text-text-muted">Some filters couldn’t be loaded. You can still view jobs.</p> : null}
    </div>
  );
}
