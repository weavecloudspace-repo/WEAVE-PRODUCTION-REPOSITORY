import { useWorkspaceFilters } from "../../hooks/useWorkspaceFilters";
import { readFilterScope, replaceFilterScope } from "../../utils/workspaceFilters";
import FilterListFeedback from "../../components/shared/FilterListFeedback";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { CheckCircle2, FilePenLine, FileText, RefreshCw, Search, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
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
import {
  openTeacherComment, teacherCommentChoices, teacherCommentSelection,
} from "../../features/report-comments/teacherCommentEditor.js";
import { displayTeacherCommentStatus, filterStudentCommentRows } from "../../features/report-comments/filterStudentCommentRows";
import { teacherBroadsheetCommentTotals } from "../../features/report-comments/teacherBroadsheetCommentTotals";

import { BroadsheetRosterIdentity } from "./BroadsheetStudentPortrait";
import { BroadsheetResultDrawer } from "./TeacherBroadsheetResultPage";

const PAGE_SIZE = 50;
const COMMENT_SOURCES = [
  ["default", "Default"],
  ["template", "Saved comments"],
  ["manual", "Manual"],
];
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
  const [searchParams, setSearchParams] = useSearchParams();
  const { saved, remember } = useWorkspaceFilters("teacher-broadsheet");
  const { state } = useLocation();
  const scopeFields = ["class_id", "academic_session_id", "academic_term_id"];
  const [initial] = useState(() => readFilterScope(searchParams, saved, scopeFields));
  const rosterRequest = useRef(null);
  const [assignmentScope, setAssignmentScope] = useState(null);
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
  const [settledTermsSessionId, setSettledTermsSessionId] = useState("");
  const [settledRosterKey, setSettledRosterKey] = useState("");
  const [editor, setEditor] = useState(null);
  const [readinessStudentId, setReadinessStudentId] = useState(null);
  const [resultStudentId, setResultStudentId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [studentStatus, setStudentStatus] = useState(() => STATUS_OPTIONS.some((option) => option.value === initial.status) ? initial.status : "all");
  const [studentSearch, setStudentSearch] = useState(() => state?.broadsheetSearch || initial.search || "");
  const rememberBroadsheet = (patch) => {
    remember({ class_id: classId, academic_session_id: sessionId, academic_term_id: termId,
      status: studentStatus, search: studentSearch, ...patch });
    replaceFilterScope(searchParams, setSearchParams, scopeFields, patch, { resetPage: true });
  };

  const startupRosterKey = classId && sessionId && termId && terms.some((item) => item.id === termId)
    ? new URLSearchParams({ class_id: classId, academic_session_id: sessionId, academic_term_id: termId }).toString()
    : "";
  useDashboardStartupPending(
    loading || Boolean(sessionId && settledTermsSessionId !== sessionId)
      || Boolean(startupRosterKey && settledRosterKey !== startupRosterKey),
    "Loading comment workspace...",
  );

  useEffect(() => {
    let active = true;
    Promise.all([
      reportCommentService.getTeacherCommentScope(),
      academicService.listTeacherSessions({ limit: 100 }),
    ])
      .then(([scopeResponse, sessionResponse]) => {
        if (!active) return;
        setAssignmentScope(scopeResponse);
        setSessions(asItems(sessionResponse));
        const requested = initial;
        const classes = scopeResponse?.classes || [];
        setClassId(
          classes.find((item) => item.class_id === requested.class_id)?.class_id ||
            classes[0]?.class_id || "",
        );
        setSessionId(
          asItems(sessionResponse).find((item) => item.id === requested.academic_session_id)?.id ||
            scopeResponse?.academic_session_id ||
            asItems(sessionResponse).find((item) => item.is_current)?.id ||
            asItems(sessionResponse)[0]?.id ||
            "",
        );
        setTermId(requested.academic_term_id || scopeResponse?.academic_term_id || "");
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
  }, [initial]);

  useEffect(() => {
    let active = true;
    // Suggestions are only needed when opening the editor and do not block the roster.
    reportCommentService.listTeacherTemplates()
      .then((response) => {
        if (active) setTemplates(asItems(response).filter((item) => item.status === "active"));
      })
      .catch((requestError) => {
        if (active) showError(parseApiError(requestError, "Failed to load comment templates.").message);
      });
    return () => { active = false; };
  }, [showError]);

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
        if (active) setError(parseApiError(requestError, "Failed to load academic terms.").message);
      })
      .finally(() => {
        if (active) setSettledTermsSessionId(sessionId);
      });
    return () => {
      active = false;
    };
  }, [sessionId, showError]);

  const fetchBroadsheet = useCallback(async ({ quiet = false, controller } = {}) => {
    rosterRequest.current?.abort();
    if (!quiet) {
      setRosterData(null);
      setPortraitState(null);
    }
    if (!classId || !sessionId || !termId || !terms.some((item) => item.id === termId)) {
      setRosterLoading(false);
      return;
    }
    rosterRequest.current = controller;
    const scope = { class_id: classId, academic_session_id: sessionId, academic_term_id: termId };
    const requestKey = new URLSearchParams(scope).toString();
    if (!quiet) setRosterLoading(true);
    setError("");
    try {
      const response = await reportCommentService.listTeacherStudentComments(scope, {
        signal: controller.signal,
      });
      if (!controller.signal.aborted) {
        setRosterData({ key: requestKey, rows: asItems(response) });
      }
    } catch (requestError) {
      if (!controller.signal.aborted) {
        const parsed = parseApiError(requestError, "Failed to load student comment readiness.");
        setError(parsed.message);
        if ([401, 403, 404].includes(parsed.status)) {
          setRosterData(null);
          setPortraitState(null);
          // Keep only the teacher's unsaved wording, not unavailable roster
          // or grade details, and make the editor read-only.
          setEditor((current) => current && ({
            text: current.text, mode: "manual", templateId: "", inaccessible: true,
            row: { academic_ready: false },
          }));
        }
      }
    } finally {
      if (!controller.signal.aborted) {
        setSettledRosterKey(requestKey);
        setRosterLoading(false);
      }
    }
  }, [classId, sessionId, termId, terms]);
  const broadsheetKey = JSON.stringify([classId, sessionId, termId, terms.some((item) => item.id === termId)]);
  const reloadBroadsheet = useAcademicRequestQueue(broadsheetKey, fetchBroadsheet);

  useEffect(() => {
    reloadBroadsheet();
    return () => rosterRequest.current?.abort();
  }, [reloadBroadsheet]);

  useAcademicRealtime({ enabled: Boolean(classId && termId), domains: ["broadsheet"], classId, termId },
    () => void reloadBroadsheet({ quiet: true }));

  useEffect(() => {
    const onFinished = ({ detail }) => {
      if (!detail) return;
      const sameScope = detail.class_id === classId &&
        detail.academic_session_id === sessionId && detail.academic_term_id === termId;
      // The cards and rows share the same selected class and academic period.
      if (sameScope) void reloadBroadsheet({ quiet: true });
    };
    window.addEventListener(TEACHER_COMMENT_JOB_FINISHED, onFinished);
    return () => window.removeEventListener(TEACHER_COMMENT_JOB_FINISHED, onFinished);
  }, [classId, sessionId, termId, reloadBroadsheet]);

  const classOptions = useMemo(
    () => (assignmentScope?.classes || []).map((item) => ({ value: item.class_id, label: item.class_name })),
    [assignmentScope],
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
  const scopedRoster = rosterData?.key === resultScope ? rosterData : null;
  const rows = useMemo(() => scopedRoster?.rows || [], [scopedRoster]);
  const totals = useMemo(
    () => scopedRoster ? teacherBroadsheetCommentTotals(scopedRoster.rows) : null,
    [scopedRoster],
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
  const editorCurrentRow = editor && rows.find(({ student_id }) => student_id === editor.row.student_id);
  const editorConflict = Boolean(editor?.inaccessible || (editor && scopedRoster && (!editorCurrentRow ||
    JSON.stringify([editor.row.comment, editor.row.academic_ready, editor.row.average]) !==
    JSON.stringify([editorCurrentRow.comment, editorCurrentRow.academic_ready, editorCurrentRow.average]))));
  const editorChoices = useMemo(
    () => teacherCommentChoices(templates, editor?.row.average),
    [templates, editor?.row.average],
  );
  const editorTemplateOptions = useMemo(() => editorChoices.map((item) => ({
    value: item.id,
    label: commentOptionLabel(item),
    description: item.is_default
      ? `Default for ${Number(item.minimum_score)}%–${Number(item.maximum_score)}%`
      : `${Number(item.minimum_score)}%–${Number(item.maximum_score)}%`,
  })), [editorChoices]);
  const selection = teacherCommentSelection(editor, editorChoices);
  const canSave = Boolean(selection && !busy && !editorConflict);
  const openEditor = (row) => setEditor(openTeacherComment(row, templates));

  const save = async (submit) => {
    if (!canSave) return;
    setBusy(true);
    const payload = {
      academic_session_id: sessionId,
      academic_term_id: termId,
      ...selection,
      expected_updated_at: editor.row.comment?.updated_at ?? null,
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
      await reloadBroadsheet({ quiet: true, priority: true });
    } catch (requestError) {
      const error = parseApiError(
        requestError,
        submit ? "Failed to submit teacher comment." : "Failed to save draft.",
      );
      showError(error.message);
      if (error.status === 409) await reloadBroadsheet({ quiet: true, priority: true });
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <DashboardLayout role="teacher" title="Broadsheet">
        <LoadingState label="Loading comment workspace..." startup />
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

        {!assignmentScope?.class_teacher_class_count ? (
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
                ["Comments to submit", totals?.students_requiring_comments ?? "—"],
                ["Draft", totals?.draft_comments ?? "—"],
                ["Submitted", totals?.submitted_comments ?? "—"],
                ["Needs review", totals?.needs_review_comments ?? "—", "Included in comments to submit"],
                ["Completion", totals ? `${totals.comment_completion_percent}%` : "—"],
              ].map(([label, value, detail]) => (
                <Card key={label} className="rounded-lg p-4">
                  <p className="text-xs font-semibold uppercase text-text-muted">{label}</p>
                  <p className="mt-2 text-2xl font-semibold text-text">{value}</p>
                  {detail && <p className="mt-1 text-xs text-text-muted">{detail}</p>}
                </Card>
              ))}
            </section>

            <Card className="rounded-lg p-4 sm:p-5">
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <SelectField label="Class" value={classId} options={classOptions} onChange={(value) => { setPage(1); setClassId(value); rememberBroadsheet({ class_id: value }); }} />
                <SelectField label="Academic session" value={sessionId} options={sessionOptions} onChange={(value) => { setPage(1); setTerms([]); setTermId(""); setSessionId(value); rememberBroadsheet({ academic_session_id: value, academic_term_id: "" }); }} />
                <SelectField label="Academic term" value={termId} options={termOptions} onChange={(value) => { setPage(1); setTermId(value); rememberBroadsheet({ academic_term_id: value }); }} disabled={!sessionId} />
                <SelectField label="Comment status" value={studentStatus} options={STATUS_OPTIONS} searchable={false}
                  onChange={(value) => { setPage(1); setStudentStatus(value); rememberBroadsheet({ status: value }); }} />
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
                      onChange={(event) => { setPage(1); setStudentSearch(event.target.value); rememberBroadsheet({ search: event.target.value }); }}
                      placeholder="Search name or admission number"
                    />
                  </label>
                  <Button type="button" size="small" variant="outline" onClick={() => void reloadBroadsheet({ quiet: false })} disabled={rosterLoading}>
                    <RefreshCw className="h-4 w-4" /> Refresh
                  </Button>
                </div>
              </div>
              {rosterLoading ? (
                <FilterListFeedback updating label="Updating student readiness…" />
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
        title={editor && !editor.inaccessible ? `Teacher comment · ${editor.row.student_name || editor.row.admission_number}` : "Teacher comment"}
        description="Use a saved comment for this score or write your own. Review the wording before submitting."
        onClose={() => !busy && setEditor(null)}
        closeOnOverlay={!busy}
      >
        {editor ? (
          <div className="space-y-4">
            <div className="rounded-lg bg-surface-muted/35 p-3 text-sm">
              <span className="text-text-muted">Overall performance</span>
              <p className="font-semibold text-text">{editor.row.average != null ? `${editor.row.average}%` : "—"}</p>
            </div>
            <fieldset disabled={!editor.row.academic_ready} className="min-w-0 space-y-3">
              <legend className="text-sm font-semibold text-text-soft">Comment source</legend>
              <div className="grid grid-cols-[1fr_1.5fr_1fr] rounded-xl border border-border bg-surface p-1">
                {COMMENT_SOURCES.map(([mode, label]) => (
                  <label key={mode} className="relative flex min-w-0">
                    <input
                      className="peer sr-only"
                      type="radio"
                      name="teacher-comment-source"
                      checked={editor.mode === mode}
                      disabled={busy}
                      onChange={() => setEditor((current) => ({ ...current, mode }))}
                    />
                    <span className="flex min-h-11 w-full cursor-pointer items-center justify-center rounded-lg px-1 text-center text-sm font-medium text-text-soft peer-checked:bg-primary peer-checked:text-primary-foreground peer-focus-visible:ring-2 peer-focus-visible:ring-primary peer-focus-visible:ring-offset-2 peer-disabled:cursor-default">
                      {label}
                    </span>
                  </label>
                ))}
              </div>
              {editor.mode === "manual" ? (
                <>
                  <label className="block">
                    <span className="mb-1.5 block text-sm font-semibold text-text-soft">Class-teacher comment</span>
                    <textarea
                      className="input-base min-h-36"
                      maxLength={2000}
                      value={editor.text}
                      disabled={busy}
                      onChange={(event) => {
                        const text = event.target.value;
                        setEditor((current) => ({ ...current, text }));
                      }}
                    />
                  </label>
                  {editor.row.academic_ready ? (
                    <p className="text-sm text-text-muted">You can switch options and return to this text while the editor is open.</p>
                  ) : null}
                </>
              ) : (
                <>
                  {editor.mode === "template" && editorChoices.length > 0 ? (
                    <SelectField
                      label="My matching comments"
                      value={editor.templateId}
                      options={editorTemplateOptions}
                      onChange={(templateId) => setEditor((current) => ({ ...current, templateId }))}
                      placeholder="Choose a saved comment"
                      disabled={busy || !editor.row.academic_ready}
                    />
                  ) : null}
                  <div role="status" className="rounded-xl bg-surface-muted/70 p-3 text-sm text-text-soft">
                    {selection ? (
                      <>
                        <p className="font-semibold">{editor.mode === "default" ? "Default suggestion" : "Saved comment"}</p>
                        <p className="mt-1 whitespace-pre-wrap break-words text-text">{selection.comment_text}</p>
                      </>
                    ) : editor.mode === "default" ? "No default matches this score. Choose Manual to write a comment."
                      : editorChoices.length ? "Choose a saved comment to preview it."
                      : "No saved comments match this score. Choose Manual to write a comment."}
                  </div>
                </>
              )}
            </fieldset>
            {!editor.row.academic_ready ? (
              <div className="rounded-xl border border-warning/30 bg-warning-soft px-3 py-2 text-sm text-amber-800">This older draft is preserved for review but remains read-only until all expected results are finalized and locked.</div>
            ) : null}
            {editorConflict ? <p role="status" className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm text-text">
              The saved comment or result readiness changed. Your draft remains here. Copy any wording you want to keep, then close and reopen the editor before saving.
            </p> : null}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" disabled={!canSave} onClick={() => save(false)}>{busy ? "Saving..." : "Save Draft"}</Button>
              <Button type="button" disabled={!canSave} onClick={() => save(true)}>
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
