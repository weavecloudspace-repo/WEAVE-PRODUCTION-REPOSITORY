import { CheckCircle2, FilePenLine, FileText, RefreshCw, Search, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import EmptyState from "../../components/shared/EmptyState";
import LoadingState from "../../components/shared/LoadingState";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import Modal from "../../components/ui/Modal";
import SearchableSelect from "../../components/ui/SearchableSelect";
import TeacherCommentJobActions from "../../features/academic-jobs/TeacherCommentJobActions";
import { useToast } from "../../hooks/useToast";
import { TEACHER_COMMENT_JOB_FINISHED } from "../../services/academicJobsService";
import { academicService } from "../../services/academicService";
import { parseApiError } from "../../services/api";
import { reportCommentService } from "../../services/reportCommentService";
import StudentReadinessConflictsModal from "../../features/academic-admin/StudentReadinessConflictsModal";
import { teacherReadinessConflicts } from "../../features/academic-admin/reportReadinessConflicts.js";
import { displayTeacherCommentStatus, filterStudentCommentRows } from "../../features/report-comments/filterStudentCommentRows";

import { BroadsheetRosterIdentity } from "./BroadsheetStudentPortrait";
import { BroadsheetResultDrawer } from "./TeacherBroadsheetResultPage";

const PAGE_SIZE = 50;
const STATUS_OPTIONS = [
  { value: "all", label: "All statuses" },
  { value: "needs_attention", label: "Needs my attention" },
  { value: "not_started", label: "Not started" },
  { value: "draft", label: "Draft" },
  { value: "submitted", label: "Submitted" },
  { value: "needs_review", label: "Needs review" },
  { value: "admin_override", label: "Admin override" },
];
const COMMENT_LABELS = Object.fromEntries(STATUS_OPTIONS.map(({ value, label }) => [value, label]));

const asItems = (response) =>
  Array.isArray(response)
    ? response
    : Array.isArray(response?.items)
      ? response.items
      : [];

const titleCase = (value) =>
  String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());

const commentOptionLabel = (template) => {
  const text = String(template?.text || "").trim();
  if (!text) return "Saved comment";
  return text.length > 90 ? `${text.slice(0, 87)}...` : text;
};

const statusVariant = (status) => {
  const value = String(status || "").toLowerCase();
  if (value === "submitted") return "success";
  if (value === "admin_override") return "info";
  if (value === "needs_review") return "error";
  if (value === "draft") return "warning";
  return "default";
};

function SelectField({ label, value, options, onChange, placeholder, disabled, searchable = true }) {
  return (
    <SearchableSelect
      label={label}
      value={value || ""}
      options={options}
      placeholder={placeholder || "Select"}
      clearable={false}
      searchable={searchable}
      buttonClassName="rounded-lg"
      disabled={disabled}
      onChange={onChange}
    />
  );
}

function TeacherStudentCommentsPage() {
  const { showSuccess, showError } = useToast();
  const [searchParams] = useSearchParams();
  const { state } = useLocation();
  const initialScope = useRef({
    class_id: searchParams.get("class_id"),
    academic_session_id: searchParams.get("academic_session_id"),
    academic_term_id: searchParams.get("academic_term_id"),
  });
  const rosterRequest = useRef(null);
  const summaryRequest = useRef(null);
  const [summary, setSummary] = useState(null);
  const [summaryError, setSummaryError] = useState("");
  const [sessions, setSessions] = useState([]);
  const [terms, setTerms] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [rosterData, setRosterData] = useState(null);
  const [portraitState, setPortraitState] = useState(null);
  const [page, setPage] = useState(() => {
    const requested = Number(searchParams.get("page"));
    return Number.isSafeInteger(requested) && requested > 0 ? requested : 1;
  });
  const [classId, setClassId] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [termId, setTermId] = useState("");
  const [loading, setLoading] = useState(true);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [editor, setEditor] = useState(null);
  const [readinessStudentId, setReadinessStudentId] = useState(null);
  const [resultStudentId, setResultStudentId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [studentStatus, setStudentStatus] = useState("all");
  const [studentSearch, setStudentSearch] = useState(() => state?.broadsheetSearch || "");

  useEffect(() => {
    let active = true;
    Promise.all([
      reportCommentService.getTeacherCommentSummary(),
      academicService.listTeacherSessions({ limit: 100 }),
      reportCommentService.listTeacherTemplates(),
    ])
      .then(([summaryResponse, sessionResponse, templateResponse]) => {
        if (!active) return;
        setSummary(summaryResponse);
        setSessions(asItems(sessionResponse));
        setTemplates(asItems(templateResponse).filter((item) => item.status === "active"));
        const requested = initialScope.current;
        const classes = summaryResponse?.classes || [];
        setClassId(
          classes.find((item) => item.class_id === requested.class_id)?.class_id ||
            classes[0]?.class_id || "",
        );
        setSessionId(
          asItems(sessionResponse).find((item) => item.id === requested.academic_session_id)?.id ||
            summaryResponse?.academic_session_id ||
            asItems(sessionResponse).find((item) => item.is_current)?.id ||
            asItems(sessionResponse)[0]?.id ||
            "",
        );
        setTermId(requested.academic_term_id || summaryResponse?.academic_term_id || "");
      })
      .catch((requestError) => {
        if (active) setError(parseApiError(requestError, "Failed to load comment workspace.").message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!sessionId) {
      setTerms([]);
      setTermId("");
      return;
    }
    let active = true;
    academicService
      .listTeacherTerms({ academic_session_id: sessionId, limit: 100 })
      .then((response) => {
        if (!active) return;
        const items = asItems(response);
        setTerms(items);
        setTermId((current) =>
          items.some((item) => item.id === current)
            ? current
            : items.find((item) => item.is_current)?.id || items[0]?.id || "",
        );
      })
      .catch((requestError) => {
        if (active) showError(parseApiError(requestError, "Failed to load academic terms.").message);
      });
    return () => {
      active = false;
    };
  }, [sessionId, showError]);

  const reloadSummary = useCallback(async () => {
    summaryRequest.current?.abort();
    const controller = new AbortController();
    summaryRequest.current = controller;
    setSummaryError("");
    try {
      const response = await reportCommentService.getTeacherCommentSummary({ signal: controller.signal });
      if (!controller.signal.aborted) setSummary(response);
    } catch {
      if (!controller.signal.aborted) setSummaryError("Totals couldn’t be updated. Try Refresh.");
    }
  }, []);

  useEffect(() => () => summaryRequest.current?.abort(), []);

  const loadRoster = useCallback(async ({ quiet = false } = {}) => {
    rosterRequest.current?.abort();
    if (!quiet) {
      setRosterData(null);
      setPortraitState(null);
    }
    if (!classId || !sessionId || !termId || !terms.some((item) => item.id === termId)) {
      setRosterLoading(false);
      return;
    }
    const controller = new AbortController();
    rosterRequest.current = controller;
    const scope = { class_id: classId, academic_session_id: sessionId, academic_term_id: termId };
    if (!quiet) setRosterLoading(true);
    setError("");
    try {
      const response = await reportCommentService.listTeacherStudentComments(scope, {
        signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        setRosterData({ key: new URLSearchParams(scope).toString(), rows: asItems(response) });
      }
    } catch (requestError) {
      if (!controller.signal.aborted) {
        setError(parseApiError(requestError, "Failed to load student comment readiness.").message);
      }
    } finally {
      if (!controller.signal.aborted) setRosterLoading(false);
    }
  }, [classId, sessionId, termId, terms]);

  useEffect(() => {
    loadRoster();
    return () => rosterRequest.current?.abort();
  }, [loadRoster]);

  const reloadBroadsheet = useCallback(({ reloadRoster = true, quiet = true } = {}) =>
    Promise.all([reloadSummary(), ...(reloadRoster ? [loadRoster({ quiet })] : [])]),
  [reloadSummary, loadRoster]);

  useEffect(() => {
    const onFinished = ({ detail }) => {
      if (!detail) return;
      const sameScope = detail.class_id === classId &&
        detail.academic_session_id === sessionId && detail.academic_term_id === termId;
      // The KPI summary covers all assigned classes; only reload rows for the visible scope.
      void reloadBroadsheet({ reloadRoster: sameScope });
    };
    window.addEventListener(TEACHER_COMMENT_JOB_FINISHED, onFinished);
    return () => window.removeEventListener(TEACHER_COMMENT_JOB_FINISHED, onFinished);
  }, [classId, sessionId, termId, reloadBroadsheet]);

  const classOptions = useMemo(
    () => (summary?.classes || []).map((item) => ({ value: item.class_id, label: item.class_name })),
    [summary],
  );
  const sessionOptions = useMemo(
    () => sessions.map((item) => ({ value: item.id, label: item.name || item.id })),
    [sessions],
  );
  const termOptions = useMemo(
    () => terms.map((item) => ({ value: item.id, label: titleCase(item.name) })),
    [terms],
  );
  const resultScope = new URLSearchParams({
    class_id: classId,
    academic_session_id: sessionId,
    academic_term_id: termId,
  }).toString();
  const rows = useMemo(
    () => rosterData?.key === resultScope ? rosterData.rows : [],
    [rosterData, resultScope],
  );
  const readinessStudent = readinessStudentId ? rows.find((row) => row.student_id === readinessStudentId) : null;
  const filteredRows = useMemo(() => {
    return filterStudentCommentRows(rows, studentSearch, studentStatus);
  }, [rows, studentSearch, studentStatus]);
  const pageCount = Math.max(1, Math.ceil(filteredRows.length / PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visibleRows = filteredRows.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);
  const studentList = visibleRows.map((row) => row.student_id).join(",");
  const portraitRequestKey = `${resultScope}:${studentList}`;
  useEffect(() => {
    if (!studentList || !classId || !sessionId || !termId) return;
    const controller = new AbortController();
    // The existing scoped endpoint also supplies portrait URLs for the visible students.
    // Subject marks are shown only in the individual result drawer.
    reportCommentService
      .getTeacherBroadsheet(
        { class_id: classId, academic_session_id: sessionId, academic_term_id: termId,
          student_ids: studentList.split(",") },
        { signal: controller.signal },
      )
      .then((value) => {
        if (!controller.signal.aborted) {
          setPortraitState({ key: portraitRequestKey, urls: value?.student_photo_urls });
        }
      })
      .catch(() => {
        // An unavailable photo should not interrupt the roster or comment actions.
        if (!controller.signal.aborted) {
          setPortraitState({ key: portraitRequestKey, urls: null });
        }
      });
    return () => controller.abort();
  }, [classId, sessionId, termId, studentList, portraitRequestKey]);

  const portraitUrls = portraitState?.key === portraitRequestKey ? portraitState.urls : null;
  const editorTemplateOptions = useMemo(() => {
    const score = Number(editor?.row?.average);
    if (!Number.isFinite(score)) return [];
    return templates
      .filter(
        (item) =>
          Number(item.minimum_score) <= score && score <= Number(item.maximum_score),
      )
      .sort((left, right) => Number(right.is_default) - Number(left.is_default))
      .map((item) => ({
        value: item.id,
        label: commentOptionLabel(item),
        description: item.is_default
          ? `Default for ${Number(item.minimum_score)}%–${Number(item.maximum_score)}%`
          : `${Number(item.minimum_score)}%–${Number(item.maximum_score)}%`,
      }));
  }, [editor, templates]);

  const openEditor = (row) => {
    const suggested = row.suggested_template;
    setEditor({
      row,
      sourceTemplateId: row.comment?.source_template_id || suggested?.id || "",
      text: row.comment?.comment_text || suggested?.text || "",
    });
  };

  const selectTemplate = (templateId) => {
    const template = templates.find((item) => item.id === templateId);
    setEditor((current) => ({
      ...current,
      sourceTemplateId: templateId,
      text: template?.text || current.text,
    }));
  };

  const save = async (submit) => {
    if (!editor || !editor.text.trim() || !editor.row.academic_ready) return;
    setBusy(true);
    const payload = {
      academic_session_id: sessionId,
      academic_term_id: termId,
      comment_text: editor.text.trim(),
      source_template_id: editor.sourceTemplateId || null,
    };
    try {
      if (submit) {
        await reportCommentService.submitTeacherComment(editor.row.student_id, payload);
        showSuccess("Teacher comment submitted.");
      } else {
        await reportCommentService.saveTeacherCommentDraft(editor.row.student_id, payload);
        showSuccess("Comment saved as draft.");
      }
      setEditor(null);
      await reloadBroadsheet();
    } catch (requestError) {
      showError(
        parseApiError(
          requestError,
          submit ? "Failed to submit teacher comment." : "Failed to save draft.",
        ).message,
      );
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <DashboardLayout role="teacher" title="Broadsheet">
        <LoadingState label="Loading comment workspace..." />
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout
      role="teacher"
      title="Broadsheet"
      description="Review your class’s finalized marks and submit class-teacher comments without leaving the broadsheet."
    >
      <div className="space-y-5">
        {error ? <div className="rounded-2xl border border-error/30 bg-error-soft px-4 py-3 text-sm text-error">{error}</div> : null}

        {summaryError ? <p role="status" className="text-sm text-text-muted">{summaryError}</p> : null}

        {!summary?.class_teacher_class_count ? (
          <Card className="p-6">
            <EmptyState
              title="Class teacher assignment required"
              description="Student comments are available only when you are explicitly assigned as a class teacher. Subject teaching assignments do not grant this capability."
            />
          </Card>
        ) : (
          <>
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-5">
              {[
                ["Require comments", summary.students_requiring_comments],
                ["Draft", summary.draft_comments],
                ["Submitted", summary.submitted_comments],
                ["Needs review", summary.needs_review_comments],
                ["Completion", `${summary.comment_completion_percent}%`],
              ].map(([label, value]) => (
                <Card key={label} className="rounded-lg p-4">
                  <p className="text-xs font-semibold uppercase text-text-muted">{label}</p>
                  <p className="mt-2 text-2xl font-semibold text-text">{value}</p>
                </Card>
              ))}
            </section>

            <Card className="rounded-lg p-4 sm:p-5">
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <SelectField label="Class" value={classId} options={classOptions} onChange={(value) => { setPage(1); setClassId(value); }} />
                <SelectField label="Academic session" value={sessionId} options={sessionOptions} onChange={(value) => { setPage(1); setTerms([]); setTermId(""); setSessionId(value); }} />
                <SelectField label="Academic term" value={termId} options={termOptions} onChange={(value) => { setPage(1); setTermId(value); }} disabled={!sessionId} />
                <SelectField label="Comment status" value={studentStatus} options={STATUS_OPTIONS} searchable={false}
                  onChange={(value) => { setPage(1); setStudentStatus(value); }} />
              </div>
              <TeacherCommentJobActions
                classId={classId}
                sessionId={sessionId}
                termId={termOptions.some(({ value }) => value === termId) ? termId : ""}
                scopeLabel={[
                  classOptions.find(({ value }) => value === classId)?.label,
                  sessionOptions.find(({ value }) => value === sessionId)?.label,
                  termOptions.find(({ value }) => value === termId)?.label,
                ].filter(Boolean).join(" · ")}
              />
            </Card>

            <Card className="overflow-hidden rounded-lg">
              <div className="flex flex-col gap-3 border-b border-border px-4 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-5">
                <div>
                  <p className="font-semibold text-text">Class results and comments</p>
                  <p className="text-xs text-text-muted">Select View Result for subject marks. Comments use weighted performance once all expected results are locked.</p>
                </div>
                <div className="flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:items-center">
                  <label className="relative block min-w-0 sm:w-72">
                    <span className="sr-only">Search students</span>
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
                    <input
                      type="search"
                      className="input-base w-full rounded-lg pl-9"
                      value={studentSearch}
                      onChange={(event) => { setPage(1); setStudentSearch(event.target.value); }}
                      placeholder="Search name or admission number"
                    />
                  </label>
                  <Button type="button" size="small" variant="outline" onClick={() => void reloadBroadsheet({ quiet: false })} disabled={rosterLoading}>
                    <RefreshCw className="h-4 w-4" /> Refresh
                  </Button>
                </div>
              </div>
              {rosterLoading ? (
                <div className="p-6"><LoadingState label="Resolving academic readiness..." /></div>
              ) : rows.length === 0 ? (
                <div className="p-6"><EmptyState title="No students in scope" description="No students matched this class, session, and term." /></div>
              ) : filteredRows.length === 0 ? (
                <div className="p-6"><EmptyState title="No students match these filters" description="Try a different search or comment status." /></div>
              ) : (
                <div className="overflow-x-auto">
                  {studentSearch.trim() || studentStatus !== "all" ? (
                    <p className="border-b border-border px-4 py-2 text-xs text-text-muted sm:px-5">
                      Showing {filteredRows.length} of {rows.length} students
                    </p>
                  ) : null}
                  <table className="w-full text-sm">
                    <thead className="bg-surface-muted/40 text-left text-xs uppercase tracking-wide text-text-muted">
                      <tr>
                        <th scope="col" className="px-2 py-2 sm:px-3">Student</th>
                        <th scope="col" className="px-2 py-2 text-center sm:px-3">Action</th>
                        <th className="px-2 py-2 sm:px-3">Results</th>
                        <th className="px-2 py-2 sm:px-3">Overall performance</th>
                        <th className="px-2 py-2 sm:px-3">Comment</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {visibleRows.map((row) => {
                        const canOpen = row.academic_ready || Boolean(row.comment);
                        const commentStatus = displayTeacherCommentStatus(row);
                        return (
                          <tr key={row.student_id}>
                            <th scope="row" className="min-w-36 px-2 py-2 sm:px-3 text-left font-normal">
                              <BroadsheetRosterIdentity
                                name={row.student_name || row.admission_number}
                                meta={row.admission_number}
                                url={portraitUrls?.[row.student_id]}
                                studentId={row.student_id}
                                classId={classId}
                                sessionId={sessionId}
                                termId={termId}
                              />
                            </th>
                            <td className="whitespace-nowrap px-2 py-2 text-center sm:px-3">
                              <button
                                type="button"
                                onClick={() => setResultStudentId(row.student_id)}
                                aria-haspopup="dialog"
                                aria-label={`View result for ${row.student_name || row.admission_number}`}
                                className="inline-flex min-h-11 items-center justify-center gap-1 rounded-lg border border-border px-2 py-1 text-xs font-semibold text-text hover:bg-surface-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary"
                              >
                                <FileText className="hidden h-4 w-4 shrink-0 sm:block" aria-hidden="true" /> View Result
                              </button>
                            </td>
                            <td className="px-2 py-2 sm:px-3">
                              {teacherReadinessConflicts(row) ? (
                                <Button type="button" size="small" variant="outline" aria-haspopup="dialog"
                                  aria-label={`View readiness conflicts for ${row.student_name || row.admission_number}`}
                                  onClick={() => setReadinessStudentId(row.student_id)}>
                                  <TriangleAlert className="h-4 w-4 shrink-0 text-warning" aria-hidden="true" /> View conflicts
                                </Button>
                              ) : (
                                <Badge className="rounded-md" variant={row.academic_ready ? "success" : "warning"}>{row.academic_ready ? "Locked" : "Waiting for results"}</Badge>
                              )}
                            </td>
                            <td className="px-2 py-2 sm:px-3 text-text-soft">{row.average != null ? `${row.average}%` : "—"}</td>
                            <td className="px-2 py-2 sm:px-3">
                              <div className="flex items-center gap-1.5">
                                <Badge className="rounded-md" variant={statusVariant(commentStatus)}
                                  title={commentStatus === "admin_override" ? "An admin comment is on file for this report card." : undefined}>
                                  {COMMENT_LABELS[commentStatus]}
                                </Badge>
                                {canOpen && (
                                  <Button type="button" size="icon" variant="outline"
                                    aria-label={row.comment ? "Review comment" : "Write comment"}
                                    title={row.comment ? "Review comment" : "Write comment"}
                                    onClick={() => openEditor(row)}>
                                    <FilePenLine className="h-4 w-4" aria-hidden="true" />
                                  </Button>
                                )}
                              </div>
                              {commentStatus === "needs_review" ? <p className="mt-1 max-w-xs text-xs text-error">Performance or placement context changed after submission. Review and resubmit.</p> : null}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
              {pageCount > 1 ? (
                <nav aria-label="Broadsheet pages" className="flex flex-wrap items-center justify-between gap-2 border-t border-border px-4 py-3">
                  <span className="text-sm text-text-muted">Page {currentPage} of {pageCount}</span>
                  <div className="flex gap-2">
                    <Button type="button" variant="outline" size="small" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous</Button>
                    <Button type="button" variant="outline" size="small" disabled={currentPage >= pageCount} onClick={() => setPage(currentPage + 1)}>Next</Button>
                  </div>
                </nav>
              ) : null}
            </Card>
          </>
        )}
      </div>

      <StudentReadinessConflictsModal mode="teacher" row={readinessStudent} onClose={() => setReadinessStudentId(null)} />
      <BroadsheetResultDrawer
        role="teacher" studentId={resultStudentId} classId={classId} sessionId={sessionId} termId={termId}
        onClose={() => setResultStudentId(null)}
      />
      <Modal
        open={Boolean(editor)}
        title={editor ? `Teacher comment · ${editor.row.student_name || editor.row.admission_number}` : "Teacher comment"}
        description="Only saved comments covering this student's overall-performance percentage are shown. Review the final wording before submission."
        onClose={() => !busy && setEditor(null)}
        closeOnOverlay={!busy}
      >
        {editor ? (
          <div className="space-y-4">
            <div className="rounded-lg bg-surface-muted/35 p-3 text-sm">
              <span className="text-text-muted">Overall performance</span>
              <p className="font-semibold text-text">{editor.row.average != null ? `${editor.row.average}%` : "—"}</p>
            </div>
            <SelectField
              label="My matching comments"
              value={editor.sourceTemplateId}
              options={editorTemplateOptions}
              onChange={selectTemplate}
              placeholder="Write manually"
              disabled={!editor.row.academic_ready}
            />
            {editor.row.suggested_template ? (
              <div className="rounded-xl border border-primary/15 bg-primary/5 px-3 py-2 text-xs text-text-muted">
                <span className="font-semibold text-text">Default suggestion:</span> {editor.row.suggested_template.text}
              </div>
            ) : null}
            <label className="block">
              <span className="mb-1.5 block text-sm font-semibold text-text-soft">Class-teacher comment</span>
              <textarea className="input-base min-h-36" maxLength={2000} value={editor.text} disabled={!editor.row.academic_ready} onChange={(event) => setEditor((current) => ({ ...current, text: event.target.value }))} />
            </label>
            {!editor.row.academic_ready ? (
              <div className="rounded-xl border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-amber-800">This older draft is preserved for review but remains read-only until all expected results are finalized and locked.</div>
            ) : null}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" disabled={busy || !editor.text.trim() || !editor.row.academic_ready} onClick={() => save(false)}>{busy ? "Saving..." : "Save Draft"}</Button>
              <Button type="button" disabled={busy || !editor.text.trim() || !editor.row.academic_ready} onClick={() => save(true)}>
                <CheckCircle2 className="h-4 w-4" /> {busy ? "Submitting..." : "Submit"}
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>
    </DashboardLayout>
  );
}

export default TeacherStudentCommentsPage;
