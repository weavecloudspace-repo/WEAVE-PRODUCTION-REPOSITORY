import FilterListFeedback from "../../components/shared/FilterListFeedback";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { Eye, FileText } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import EmptyState from "../../components/shared/EmptyState";
import LoadingState from "../../components/shared/LoadingState";
import ReportCardPreview from "../../components/shared/ReportCardPreview";
import useReportCardPreview from "../../components/shared/useReportCardPreview";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import SearchableSelect from "../../components/ui/SearchableSelect";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";

const PAGE_SIZE = 25;
const EMPTY_FILTERS = { classes: [], sessions: [], terms: [] };

function options(items, emptyLabel) {
  return [{ value: "", label: emptyLabel }, ...items.map(({ id, name }) => ({ value: id, label: name }))];
}

function TeacherReportCardList({ onPreview }) {
  const [params, setParams] = useSearchParams();
  const classId = params.get("class_id") || "";
  const sessionId = params.get("academic_session_id") || "";
  const termId = params.get("academic_term_id") || "";
  const requestedPage = Number(params.get("page") || 1);
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage < 1000000
    ? requestedPage : 1;
  const pageKey = JSON.stringify([classId, sessionId, termId, page]);
  const [filters, setFilters] = useState(null);
  const [result, setResult] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const current = result?.key === pageKey && result.attempt === attempt ? result : null;
  const updating = Boolean(result && !current);
  const displayed = current ?? (updating && result?.data ? result : null);

  const loadFilters = useAcademicRequestQueue("report-card-filters", async ({ controller, quiet }) => {
    await reportCardService.getTeacherReportCardFilters({ signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setFilters({ data });
    }).catch((error) => {
      if (!controller.signal.aborted && (!quiet || [401, 403, 404].includes(error?.response?.status ?? error?.status))) {
        setFilters({ error: getErrorMessage(error, "Could not load report card filters.") });
      }
    });
  });

  const loadCards = useAcademicRequestQueue(JSON.stringify([pageKey, attempt]), async ({ controller, quiet }) => {
    await reportCardService.listTeacherReportCards({
      class_id: classId,
      academic_session_id: sessionId,
      academic_term_id: termId,
      skip: (page - 1) * PAGE_SIZE,
      limit: PAGE_SIZE,
    }, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setResult({ key: pageKey, attempt, data });
    }).catch((error) => {
      if (!controller.signal.aborted && (!quiet || [401, 403, 404].includes(error?.response?.status ?? error?.status))) {
        setResult({ key: pageKey, attempt, error: getErrorMessage(error, "Could not load report cards.") });
      }
    });
  });
  useEffect(() => { void loadFilters(); }, [loadFilters]);
  useEffect(() => { void loadCards(); }, [loadCards]);
  useAcademicRealtime({ domains: ["report_cards"], classId, termId }, () => {
    void loadFilters({ quiet: true });
    void loadCards({ quiet: true });
  });

  function updateFilter(key, value) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      if (value) next.set(key, value);
      else next.delete(key);
      if (key === "academic_session_id") next.delete("academic_term_id");
      next.delete("page");
      return next;
    });
  }

  function goToPage(value) {
    setParams((previous) => {
      const next = new URLSearchParams(previous);
      if (value > 1) next.set("page", String(value));
      else next.delete("page");
      return next;
    });
  }

  const { classes, sessions, terms } = filters?.data ?? EMPTY_FILTERS;
  const choices = terms
    .filter((term) => !sessionId || term.academic_session_id === sessionId)
    .map((term) => ({
      ...term,
      name: sessionId ? term.name : [term.name, sessions.find(({ id }) => id === term.academic_session_id)?.name]
        .filter(Boolean).join(" / "),
    }));
  const { items = [], total = 0 } = displayed?.data ?? {};

  return (
    <div className="space-y-4">
      <Card className="grid gap-3 p-4 sm:grid-cols-3">
        <SearchableSelect label="Class" value={classId} disabled={!filters?.data}
          options={options(classes, "All assigned classes")} onChange={(value) => updateFilter("class_id", value)} />
        <SearchableSelect label="Session" value={sessionId} disabled={!filters?.data}
          options={options(sessions, "All sessions")} onChange={(value) => updateFilter("academic_session_id", value)} />
        <SearchableSelect label="Term" value={termId} disabled={!filters?.data}
          options={options(choices, "All terms")} onChange={(value) => updateFilter("academic_term_id", value)} />
        {filters?.error && <p role="alert" className="text-sm text-error sm:col-span-3">{filters.error}</p>}
      </Card>

      <Card className="overflow-hidden">
        {!result && <LoadingState label="Loading report cards…" startup />}
        {current?.error && <div role="alert" className="space-y-2 p-4 text-sm text-error">
          <p>{current.error}</p>
          <Button type="button" variant="outline" onClick={() => setAttempt((n) => n + 1)}>Retry loading</Button>
        </div>}
        <FilterListFeedback updating={updating} label="Updating report cards…">
        {current?.data && items.length === 0 && (
          <div className="p-5">
            <EmptyState icon={FileText} title="No report cards found"
              description="Only current published reports for your assigned classes appear here. Try another filter if needed." />
          </div>
        )}
        {items.length > 0 && (
          <ul aria-label="Published report cards" className="divide-y divide-border">
            {items.map((card) => (
              <li key={card.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 sm:flex-nowrap">
                <div className="min-w-0 flex-1">
                  <h2 className="break-words font-semibold text-text">{card.student_name}</h2>
                  <p className="text-sm text-text-muted">{[card.admission_number, card.class_name].filter(Boolean).join(" · ")}</p>
                </div>
                <p className="text-sm text-text-muted">
                  {card.academic_session_name} / {card.academic_term_name}
                </p>
                <span className="text-sm font-medium tabular-nums text-text">
                  {card.average_score == null ? "–" : `${card.average_score} / 100`}
                </span>
                <Button variant="outline" size="small" onClick={() => onPreview(card.id)}
                  aria-label={`Preview ${card.student_name}'s report for ${card.academic_session_name} / ${card.academic_term_name}`}>
                  <Eye aria-hidden="true" className="h-4 w-4" /> Preview
                </Button>
              </li>
            ))}
          </ul>
        )}
        {displayed?.data && (total > PAGE_SIZE || page > 1) && (
          <nav aria-label="Report card pages" className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-3">
            <p className="text-sm text-text-muted">{items.length ? `${(page - 1) * PAGE_SIZE + 1}–${(page - 1) * PAGE_SIZE + items.length} of ${total}` : `${total} reports`}</p>
            <div className="flex gap-2">
              <Button variant="outline" size="small" disabled={page <= 1} onClick={() => goToPage(page - 1)}>Previous</Button>
              <Button variant="outline" size="small" disabled={page * PAGE_SIZE >= total} onClick={() => goToPage(page + 1)}>Next</Button>
            </div>
          </nav>
        )}
        </FilterListFeedback>
      </Card>
    </div>
  );
}

export default function TeacherReportCardsPage() {
  const preview = useReportCardPreview("teacher");
  return (
    <DashboardLayout role="teacher" title={preview.cardId ? "Report card preview" : "Report Cards"}
      description="Read-only access to published reports for your assigned classes.">
      {preview.cardId ? (
        <ReportCardPreview role="teacher" card={preview.card}
          loading={preview.loading} error={preview.error} onBack={preview.close} />
      ) : <TeacherReportCardList onPreview={preview.open} />}
    </DashboardLayout>
  );
}
