import FilterListFeedback from "../../components/shared/FilterListFeedback";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import { FileText, MessageSquareWarning, RotateCcw, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import DashboardLayout from "../../components/layout/DashboardLayout";
import PageBackAction from "../../components/shared/PageBackAction";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import { Input, SelectControl } from "../../features/academic-admin/AcademicWorkspacePrimitives";
import {
  loadAcademicResultPeriods,
  resolveAcademicResultPeriod,
  termForSession,
  termsForSession,
} from "../../features/academic-admin/academicResultPeriods";
import ReadinessRowMenu from "../../features/academic-admin/ReadinessRowMenu";
import StudentReadinessConflictsModal from "../../features/academic-admin/StudentReadinessConflictsModal";
import TeacherCommentOverrideModal from "../../features/academic-admin/TeacherCommentOverrideModal";
import { useToast } from "../../hooks/useToast";
import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { getErrorMessage } from "../../services/api";
import { reportCommentService } from "../../services/reportCommentService";
import { BroadsheetRosterIdentity } from "../teacher/BroadsheetStudentPortrait";
import { BroadsheetResultDrawer } from "../teacher/TeacherBroadsheetResultPage";

const PAGE_SIZE = 30;
const READINESS_OPTIONS = [
  { value: "", label: "All statuses" },
  { value: "ready", label: "Ready" },
  { value: "waiting_for_results", label: "Waiting for results" },
  { value: "override_required", label: "Teacher comment needs attention" },
];
const READINESS_VALUES = new Set(READINESS_OPTIONS.map(({ value }) => value));
const classLabel = (row) => row.display_name || [row.academic_level_name, row.arm_label].filter(Boolean).join(" ");
const termLabel = (row) => row.display_name || row.name?.replaceAll("_", " ");
const teacherCommentLabel = {
  submitted_or_overridden: "Submitted or overridden",
  missing: "Comment missing",
  needs_review: "Comment needs review",
};
const rosterGrid = "sm:grid sm:grid-cols-[minmax(0,1.7fr)_minmax(5rem,.6fr)_minmax(8rem,1fr)_auto] sm:items-center sm:gap-4 lg:gap-6";

async function loadClasses() {
  const classes = [];
  for (let skip = 0; ; skip += 100) {
    const { items } = await classService.getClasses({ skip, limit: 100, includeArchived: true });
    classes.push(...items);
    if (items.length < 100) return classes;
  }
}

export default function AdminStudentBroadsheetPage() {
  const [params, setParams] = useSearchParams();
  const [base, setBase] = useState(null);
  const [baseError, setBaseError] = useState("");
  const [query, setQuery] = useState(() => (params.get("search") || "").slice(0, 120));
  const [search, setSearch] = useState(query.trim());
  const [page, setPage] = useState(0);
  const [loadVersion, setLoadVersion] = useState(0);
  const [data, setData] = useState(null);
  const [menuId, setMenuId] = useState(null);
  const [conflict, setConflict] = useState(null);
  const [result, setResult] = useState(null);
  const [override, setOverride] = useState(null);
  const [saving, setSaving] = useState(false);
  const { showSuccess, showError } = useToast();

  useEffect(() => {
    let active = true;
    Promise.all([loadAcademicResultPeriods(academicService), loadClasses()])
      .then(([periods, classes]) => { if (active) setBase({ ...periods, classes }); })
      .catch((error) => { if (active) setBaseError(getErrorMessage(error, "Could not load Broadsheet filters.")); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      if (search !== query.trim()) {
        setPage(0);
        setSearch(query.trim());
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query, search]);

  const classId = params.get("class_id") || "";
  const levelId = params.get("academic_level_id") || "";
  const statusParam = params.get("readiness_status") || "";
  const readinessStatus = READINESS_VALUES.has(statusParam) ? statusParam : "";
  const { session, term } = resolveAcademicResultPeriod(base?.sessions || [], base?.terms || [], {
    academic_session_id: params.get("academic_session_id"),
    academic_term_id: params.get("academic_term_id"),
  });
  const sessionId = session?.id || "";
  const termId = term?.id || "";
  const request = useMemo(() => ({
    class_id: classId, academic_level_id: levelId, academic_session_id: sessionId, academic_term_id: termId,
    search, readiness_status: readinessStatus, offset: page * PAGE_SIZE, limit: PAGE_SIZE,
  }), [classId, levelId, sessionId, termId, search, readinessStatus, page]);
  const requestKey = JSON.stringify(request);
  const loadBroadsheet = useAcademicRequestQueue(JSON.stringify([requestKey, loadVersion]), async ({ controller, quiet }) => {
    if (!sessionId || !termId) return;
    try {
      const value = await reportCommentService.listAdminBroadsheet(request, { signal: controller.signal });
      if (!controller.signal.aborted) setData({ key: requestKey, value });
    } catch (error) {
      if (!controller.signal.aborted && (!quiet || [401, 403, 404].includes(error?.response?.status ?? error?.status))) {
        setData({ key: requestKey, error: getErrorMessage(error, "Could not load the student Broadsheet.") });
      }
    }
  });
  useEffect(() => { void loadBroadsheet(); }, [loadBroadsheet]);
  useAcademicRealtime({ enabled: Boolean(termId), domains: ["broadsheet"], classId, termId },
    () => void loadBroadsheet({ quiet: true }));

  const current = data?.key === requestKey ? data : null;
  useDashboardStartupPending(!baseError && (!base || Boolean(sessionId && termId && !current)), "Loading the student Broadsheet...");
  const rows = current?.value?.items || [];
  const total = current?.value?.total || 0;
  const readyOnPage = rows.filter((row) => row.report_readiness === "ready").length;
  const classOptions = (base?.classes || []).filter((item) => !levelId || item.academic_level_id === levelId);
  const levels = new Map((base?.classes || [])
    .filter((item) => item.academic_level_id)
    .map((item) => [item.academic_level_id, item.academic_level_name]));
  const selections = (updates) => {
    const next = new URLSearchParams(params);
    Object.entries(updates).forEach(([key, value]) => value ? next.set(key, value) : next.delete(key));
    setParams(next, { replace: true });
    setPage(0);
  };
  const clear = () => {
    setQuery("");
    setSearch("");
    selections({ class_id: "", academic_level_id: "", search: "", readiness_status: "" });
  };
  const overrideStudentId = override?.student.student_id;
  const overrideSessionId = override?.sessionId;
  const overrideTermId = override?.termId;
  const overrideKey = JSON.stringify([overrideStudentId, overrideSessionId, overrideTermId]);
  const loadOverride = useAcademicRequestQueue(overrideKey, async ({ controller, quiet }) => {
    if (!overrideStudentId || !overrideSessionId || !overrideTermId || (quiet && saving)) return;
    await reportCommentService.getActiveTeacherCommentOverride({
      student_id: overrideStudentId,
      academic_session_id: overrideSessionId,
      academic_term_id: overrideTermId,
    }, { signal: controller.signal })
      .then((active) => {
        if (!controller.signal.aborted) {
          setOverride((current) => {
            if (!current) return null;
            const changed = !current.loading && (current.active?.id !== active?.id ||
              current.active?.comment_text !== active?.comment_text);
            const editing = current.comment_text || current.reason || current.confirmWithdrawal;
            return { ...current, active, loading: false, loadError: "", conflict: current.conflict || Boolean(changed && editing) };
          });
        }
      })
      .catch((error) => {
        if (!controller.signal.aborted) {
          setOverride((current) => current ? {
            ...current,
            loading: false,
            loadError: getErrorMessage(error, "Could not check the current override. Close and reopen to retry."),
          } : null);
        }
      });
  });
  useEffect(() => { void loadOverride(); }, [loadOverride]);
  useAcademicRealtime({ enabled: Boolean(overrideStudentId && overrideTermId && !saving),
    domains: ["broadsheet"], classId: override?.student.class_id, termId: overrideTermId, studentId: overrideStudentId },
    () => void loadOverride({ quiet: true }));

  const withdrawOverride = async () => {
    if (!override?.active?.id || override.conflict || !override.confirmWithdrawal) return;
    setSaving(true);
    try {
      await reportCommentService.withdrawTeacherCommentOverride(override.active.id);
      setOverride(null);
      setLoadVersion((n) => n + 1);
      showSuccess("Override withdrawn. Report cards will use the valid teacher submission, if available.");
    } catch (error) {
      showError(getErrorMessage(error, "Could not withdraw the teacher comment override."));
    } finally {
      setSaving(false);
    }
  };

  const submitOverride = async (event) => {
    event.preventDefault();
    if (
      !override || override.conflict || override.loading || override.loadError || override.confirmWithdrawal
      || !override.comment_text.trim() || override.reason.trim().length < 3
    ) return;
    setSaving(true);
    try {
      await reportCommentService.overrideTeacherComment({
        student_id: override.student.student_id,
        academic_session_id: override.sessionId,
        academic_term_id: override.termId,
        comment_text: override.comment_text.trim(),
        reason: override.reason.trim(),
      });
      setOverride(null);
      setLoadVersion((n) => n + 1);
      showSuccess("Teacher comment override recorded with its audit reason.");
    } catch (error) {
      showError(getErrorMessage(error, "Could not record the teacher comment override."));
    } finally {
      setSaving(false);
    }
  };

  return (
    <DashboardLayout role="admin">
      <div className="mx-auto w-full max-w-7xl space-y-5">
        <header className="space-y-3">
          <PageBackAction to="/admin/academic/results">Back to Results</PageBackAction>
          <div>
            <h1 className="page-title">Student Broadsheet</h1>
            <p className="mt-1 text-sm text-text-muted">Review locked results and teacher comments before generating report cards.</p>
          </div>
        </header>
        {baseError ? <p className="rounded-xl border border-error/30 bg-error-soft p-4 text-error" role="alert">{baseError}</p> : null}
        <section aria-label="Broadsheet filters" className="rounded-lg border border-border bg-surface p-4 sm:p-6">
          <div className="grid min-w-0 grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4 2xl:grid-cols-7">
            <div className="col-span-2">
              <Input label="Search student" className="rounded-lg" placeholder="Name or admission number" value={query} maxLength={120}
                onChange={(event) => setQuery(event.target.value)} />
            </div>
            <SelectControl label="Level" buttonClassName="rounded-lg" value={levelId} placeholder="All levels" clearable
              options={[...levels].map(([value, label]) => ({ value, label }))}
              onChange={(value) => selections({ academic_level_id: value, class_id: "" })} />
            <SelectControl label="Class" buttonClassName="rounded-lg" value={classId} placeholder="All classes" clearable
              options={classOptions.map((item) => ({ value: item.id, label: classLabel(item) }))}
              onChange={(value) => selections({ class_id: value })} />
            <SelectControl label="Session" buttonClassName="rounded-lg" value={sessionId} required
              options={(base?.sessions || []).map((item) => ({ value: item.id, label: item.name }))}
              onChange={(value) => selections({ academic_session_id: value, academic_term_id: termForSession(base?.terms || [], value)?.id || "" })} />
            <SelectControl label="Term" buttonClassName="rounded-lg" value={termId} required
              options={termsForSession(base?.terms || [], sessionId).map((item) => ({ value: item.id, label: termLabel(item) }))}
              onChange={(value) => selections({ academic_term_id: value })} />
            <SelectControl label="Readiness status" buttonClassName="rounded-lg" value={readinessStatus}
              placeholder="All statuses" searchable={false} clearable
              options={READINESS_OPTIONS.filter(({ value }) => value)}
              onChange={(value) => selections({ readiness_status: value })} />
          </div>
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
            <Button variant="outline" type="button" onClick={clear} className="min-h-11"><RotateCcw className="h-4 w-4" /> Clear filters</Button>
            <Link to="/admin/academic/report-cards"
              className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-primary px-4 py-2 text-sm font-semibold text-white hover:bg-primary-hover">
              <FileText className="h-4 w-4" aria-hidden="true" /> Go to Report Cards
            </Link>
          </div>
        </section>

        <section aria-label="Student readiness" className="overflow-hidden rounded-lg border border-border bg-surface">
          <div className="border-b border-border px-4 py-4 sm:px-6">
            <h2 className="font-semibold text-text">Student readiness</h2>
            {current?.value ? <p className="mt-1 text-sm text-text-muted">{total} students match. On this page: {readyOnPage} ready · {rows.length - readyOnPage} need attention.</p> : null}
          </div>
          {!current && !baseError && (!base || (sessionId && termId)) ? <FilterListFeedback updating label="Updating students…" /> : null}
          {base && (!sessionId || !termId) ? <p className="p-6 text-sm text-text-muted">Select an academic session and term.</p> : null}
          {current?.error ? <div role="alert" className="p-5 text-sm text-error">{current.error} <Button type="button" variant="outline" onClick={() => setLoadVersion((n) => n + 1)}>Retry</Button></div> : null}
          {current?.value && rows.length === 0 ? <p className="p-6 text-sm text-text-muted">No students match these filters.</p> : null}
          {rows.length > 0 ? (
            <>
              <div aria-hidden="true" className={`hidden ${rosterGrid} bg-surface-muted px-6 py-3 text-xs font-semibold uppercase tracking-wide text-text-muted`}>
                <span>Student</span><span>Class</span><span>Readiness</span><span className="text-right">Actions</span>
              </div>
              <ul className="divide-y divide-border">
                {rows.map((row) => {
                  const ready = row.report_readiness === "ready";
                  const scope = { classId: row.class_id, sessionId, termId };
                  const actions = [
                    ...(!ready ? [{
                      label: "View conflicts", icon: TriangleAlert, warning: true, run: () => setConflict(row),
                    }] : []),
                    {
                      label: "Override comment", icon: MessageSquareWarning,
                      run: () => setOverride({ student: row, sessionId, termId, comment_text: "", reason: "", loading: true }),
                    },
                  ];
                  return (
                    <li key={row.student_id} className={`${rosterGrid} space-y-2 px-4 py-3.5 sm:space-y-0 sm:px-6`}>
                      <BroadsheetRosterIdentity role="admin" name={row.student_name || "Student"}
                        meta={row.admission_number} url={row.passport_photo_url} studentId={row.student_id} {...scope} />
                      <p className="text-sm font-medium text-text-soft">{row.class_name}</p>
                      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 sm:block">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant={ready ? "success" : "warning"}>{ready ? "Ready" : "Needs attention"}</Badge>
                          {row.admin_commented ? <Badge variant="info">You commented</Badge> : null}
                        </div>
                        <p className="text-xs text-text-muted sm:mt-1">{row.submitted_count}/{row.expected_count} locked · {teacherCommentLabel[row.teacher_comment_status] || "Check comment"}</p>
                        <p className="text-xs text-text-muted sm:mt-1">{row.principal_comment_status === "available" ? "Principal template matches" : "No matching principal template"}</p>
                      </div>
                      <div className="flex flex-wrap gap-2 sm:justify-end">
                        <Button type="button" variant="outline" aria-label={`View result for ${row.student_name || "student"}`}
                          aria-haspopup="dialog" onClick={() => setResult({ studentId: row.student_id, ...scope })}>View result</Button>
                        {actions.length > 0 ? <ReadinessRowMenu label={row.student_name || "Student"}
                          actions={actions} open={menuId === row.student_id}
                          onOpenChange={(open) => setMenuId((currentId) => open ? row.student_id : currentId === row.student_id ? null : currentId)}
                        /> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            </>
          ) : null}
          {current?.value && (total > PAGE_SIZE || page > 0) ? (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border p-4 sm:px-6">
              <span className="text-sm text-text-muted">Page {page + 1} of {Math.max(1, Math.ceil(total / PAGE_SIZE))}</span>
              <div className="flex gap-2">
                <Button type="button" variant="outline" disabled={!page} onClick={() => setPage((p) => p - 1)}>Previous</Button>
                <Button type="button" variant="outline" disabled={(page + 1) * PAGE_SIZE >= total} onClick={() => setPage((p) => p + 1)}>Next</Button>
              </div>
            </div>
          ) : null}
        </section>
      </div>
      <BroadsheetResultDrawer role="admin" {...result} onClose={() => setResult(null)} />
      <StudentReadinessConflictsModal row={conflict} onClose={() => setConflict(null)} />
      <TeacherCommentOverrideModal state={override} saving={saving} onChange={setOverride}
        onClose={() => setOverride(null)} onSubmit={submitOverride} onWithdraw={withdrawOverride} />
    </DashboardLayout>
  );
}
