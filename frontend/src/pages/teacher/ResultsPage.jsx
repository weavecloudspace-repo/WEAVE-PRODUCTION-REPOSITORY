import { useWorkspaceFilters } from "../../hooks/useWorkspaceFilters";
import { restoreSelection } from "../../utils/workspaceFilters";
import FilterListFeedback from "../../components/shared/FilterListFeedback";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { isOwnAcademicChange } from "../../utils/academicRealtimeScope";
import { LockKeyhole, Save, Search } from "lucide-react";
import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";

import DashboardLayout from "../../components/layout/DashboardLayout";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import Card from "../../components/ui/Card";
import Table from "../../components/ui/Table";
import EmptyState from "../../components/shared/EmptyState";
import LoadingState from "../../components/shared/LoadingState";
import { SelectField } from "../../components/academic/AcademicSelectors";
import { useToast } from "../../hooks/useToast";
import { academicService } from "../../services/academicService";
import { getErrorMessage } from "../../services/api";
import { isTmaManaged } from "../../utils/tmaManagedScores.js";
import { hybridCbtState } from "../../utils/hybridCbtState.js";
import { buildManualScores, currentAcademicContext, editableResultComponents, hasUnsavedResultScores, loadAllItems, resultReadiness, scoreDraftConflict, scoreFieldState } from "./resultsWorkspace";

const assignmentLabel = (assignment) =>
  `${assignment.subject_name || "Subject"} · ${assignment.class_name || "Class"} ${assignment.class_arm || ""}`.trim();

const studentName = (student) =>
  [student.first_name, student.last_name].filter(Boolean).join(" ") ||
  student.student_name ||
  student.admission_number ||
  "Student";

const scoreKey = (studentId, componentId) => `${studentId}:${componentId}`;

function ResultsPage() {
  const { saved, remember } = useWorkspaceFilters("teacher-results");
  const initialFilters = useRef(saved);
  const [assignments, setAssignments] = useState([]);
  const [scheme, setScheme] = useState(null);
  const [session, setSession] = useState(null);
  const [term, setTerm] = useState(null);
  const [selectedAssignmentId, setSelectedAssignmentId] = useState("");
  const [students, setStudents] = useState([]);
  const [resultsByStudent, setResultsByStudent] = useState({});
  const [drafts, setDrafts] = useState({});
  const rosterRequest = useRef(null);
  const rosterRefreshPending = useRef(false);
  const ownSaveRequests = useRef(new Set());
  const [savingStudentId, setSavingStudentId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(0);
  const requestGeneration = useRef(0);
  const { showSuccess, showError } = useToast();

  useEffect(() => {
    let mounted = true;

    async function loadContext() {
      setLoading(true);
      setError(null);
      try {
        const [assignmentResponse, assessmentScheme, sessionResponse, termResponse] =
          await Promise.all([
            academicService.listMyTeacherAssignments(),
            academicService.getTeacherAssessmentScheme(),
            loadAllItems((params) => academicService.listTeacherSessions(params)),
            loadAllItems((params) => academicService.listTeacherTerms(params)),
          ]);
        if (!mounted) return;

        const nextAssignments = assignmentResponse?.items || [];
        setAssignments(nextAssignments);
        const initial = initialFilters.current;
        const assignmentId = restoreSelection(nextAssignments, initial.assignmentId);
        setSelectedAssignmentId(assignmentId || "");
        if (assignmentId && assignmentId === initial.assignmentId) setSearch(initial.search || "");
        setScheme(assessmentScheme || null);
        const context = currentAcademicContext(sessionResponse, termResponse);
        setSession(context.session);
        setTerm(context.term);
      } catch (err) {
        if (mounted) {
          setError(getErrorMessage(err, "Could not load the teacher grading workspace."));
        }
      } finally {
        if (mounted) setLoading(false);
      }
    }

    loadContext();
    return () => {
      mounted = false;
    };
  }, []);

  const pendingRefresh = useRef(null);
  const queueRefresh = (refreshRoster) => {
    pendingRefresh.current = {
      refreshRoster: Boolean(refreshRoster || pendingRefresh.current?.refreshRoster),
    };
  };

  const fetchAssignment = async ({ quiet = false, refreshRoster = true, controller }) => {
    if (quiet && savingStudentId) { queueRefresh(refreshRoster); return; }
    refreshRoster = refreshRoster || rosterLoading || rosterRefreshPending.current;
    rosterRequest.current?.abort();
    rosterRefreshPending.current = refreshRoster;
    rosterRequest.current = controller;
    const generation = ++requestGeneration.current;
    const isCurrent = () => !controller.signal.aborted && generation === requestGeneration.current;
    if (!selectedAssignmentId || !session?.id || !term?.id) {
      setStudents([]);
      setResultsByStudent({});
      setDrafts({});
      setRosterLoading(false);
      return;
    }

    if (!quiet) { setRosterLoading(true); setError(null); }
    try {
      const [rosterResponse, resultsResponse] = await Promise.all([
        refreshRoster ? loadAllItems(
          (params) => academicService.listMyAssignmentStudents(
            selectedAssignmentId, params, { signal: controller.signal },
          ),
          controller.signal,
        ) : Promise.resolve(null),
        loadAllItems(
          (params) => academicService.listTeacherWorkspaceResults({
            ...params,
            teacher_assignment_id: selectedAssignmentId,
            academic_session_id: session.id,
            academic_term_id: term.id,
          }, { signal: controller.signal }),
          controller.signal,
        ),
      ]);
      if (!isCurrent()) return;
      const results = resultsResponse;
      const nextResults = Object.fromEntries(results.map((result) => [result.student_id, result]));
      if (rosterResponse !== null) setStudents(rosterResponse);
      setResultsByStudent(nextResults);
      setError(null);
    } catch (err) {
      if (!isCurrent()) return;
      const status = err?.response?.status ?? err?.status;
      if (quiet && ![401, 403, 404].includes(status)) return;
      setStudents([]);
      setResultsByStudent({});
      if (!quiet) setDrafts({});
      setError(getErrorMessage(err, "Could not load students and scores."));
    } finally {
      if (isCurrent()) {
        rosterRequest.current = null;
        rosterRefreshPending.current = false;
        setRosterLoading(false);
      }
    }
  };

  const assignmentKey = JSON.stringify([selectedAssignmentId, session?.id, term?.id]);
  const loadAssignment = useAcademicRequestQueue(assignmentKey, fetchAssignment);
  const loadCurrentAssignment = useEffectEvent((options) => loadAssignment(options));
  useEffect(() => {
    void loadCurrentAssignment();
    return () => rosterRequest.current?.abort();
  }, [assignmentKey]);

  const components = useMemo(
    () => [...(scheme?.components || [])].sort((a, b) => a.position - b.position),
    [scheme],
  );
  const selectedAssignment = assignments.find(
    (assignment) => assignment.id === selectedAssignmentId,
  );
  useAcademicRealtime({
    enabled: Boolean(selectedAssignmentId && term?.id),
    domains: ["results"],
    classId: selectedAssignment?.class_id,
    termId: term?.id,
    ignoreEvent: (data) => isOwnAcademicChange(data, ownSaveRequests.current),
  }, ({ rosterChanged }) => {
    if (savingStudentId) queueRefresh(rosterChanged);
    else void loadAssignment({ quiet: true, refreshRoster: rosterChanged });
  });
  useEffect(() => {
    if (!savingStudentId && pendingRefresh.current) {
      const pending = pendingRefresh.current;
      pendingRefresh.current = null;
      void loadCurrentAssignment({ quiet: true, ...pending });
    }
  }, [savingStudentId]);
  const draftScores = Object.fromEntries(Object.entries(drafts).map(([key, draft]) => [key, draft.value]));
  const hasConflict = (studentId) => components.some((component) =>
    scoreDraftConflict(drafts[scoreKey(studentId, component.id)]?.base, component, resultsByStudent[studentId]));
  const discardConflicts = (studentId) => setDrafts((current) => {
    const next = { ...current };
    for (const component of components) {
      const key = scoreKey(studentId, component.id);
      if (scoreDraftConflict(current[key]?.base, component, resultsByStudent[studentId])) delete next[key];
    }
    return next;
  });

  const filteredStudents = useMemo(() => {
    const query = search.trim().toLowerCase();
    return students.filter((student) => !query ||
      `${studentName(student)} ${student.admission_number || ""}`.toLowerCase().includes(query));
  }, [students, search]);
  const pageSize = 25;
  const visibleStudents = filteredStudents.slice(page * pageSize, (page + 1) * pageSize);
  const showActions = visibleStudents.some(
    (student) => editableResultComponents(components, resultsByStudent[student.id]).length > 0,
  );

  const changeAssignment = (id) => {
    if (id === selectedAssignmentId) return;
    remember({ assignmentId: id, search: "" });
    requestGeneration.current += 1;
    setStudents([]);
    setResultsByStudent({});
    setDrafts({});
    setError(null);
    setPage(0);
    setSearch("");
    setRosterLoading(true);
    setSelectedAssignmentId(id);
  };

  const updateScore = (studentId, componentId, value) => {
    const key = scoreKey(studentId, componentId);
    const component = components.find((item) => item.id === componentId);
    const base = scoreFieldState(component, resultsByStudent[studentId]);
    setDrafts((current) => {
      const draft = current[key]?.base ?? base;
      const normalized = value === "" ? null : Number(value);
      if (draft.score !== normalized) return { ...current, [key]: { value, base: draft } };
      const next = { ...current };
      delete next[key];
      return next;
    });
  };

  const saveStudent = async (student) => {
    if (!selectedAssignment || !session?.id || !term?.id || savingStudentId || rosterLoading || hasConflict(student.id)) return;
    if (!hasUnsavedResultScores(student.id, components, draftScores, resultsByStudent[student.id])) return;

    if (rosterRequest.current) queueRefresh(rosterRefreshPending.current);
    rosterRequest.current?.abort();
    setSavingStudentId(student.id);
    const generationAtSave = requestGeneration.current;
    try {
      const componentScores = buildManualScores(student.id, components, draftScores, resultsByStudent[student.id]);
      if (!componentScores.length) return;

      const requestId = globalThis.crypto?.randomUUID?.();
      if (requestId) {
        const ids = ownSaveRequests.current;
        ids.add(requestId);
        if (ids.size > 100) ids.delete(ids.values().next().value);
      }
      const saved = await academicService.saveTeacherResult({
        student_id: student.id,
        teacher_assignment_id: selectedAssignment.id,
        academic_session_id: session.id,
        academic_term_id: term.id,
        component_scores: componentScores,
        expected_updated_at: resultsByStudent[student.id]?.updated_at ?? null,
        status: "draft",
      }, requestId ? { headers: { "X-Request-ID": requestId } } : undefined);

      if (generationAtSave !== requestGeneration.current) return;
      setResultsByStudent((current) => ({ ...current, [student.id]: saved }));
      setDrafts((current) => {
        const next = { ...current };
        for (const key of Object.keys(next)) if (key.startsWith(`${student.id}:`)) delete next[key];
        return next;
      });
      showSuccess(`${studentName(student)} scores saved.`);
    } catch (err) {
      showError(getErrorMessage(err, "Could not save the student's manual scores."));
      if (err?.response?.data?.conflict_code === "result_version_mismatch" &&
          generationAtSave === requestGeneration.current) {
        const currentResult = err.response.data.current_result;
        if (currentResult?.student_id === student.id) {
          setResultsByStudent((current) => ({ ...current, [student.id]: currentResult }));
        } else {
          queueRefresh(false);
        }
      } else if (generationAtSave === requestGeneration.current) {
        // The write may have committed even if its HTTP response was lost.
        queueRefresh(false);
      }
    } finally {
      setSavingStudentId(null);
    }
  };

  const columns = [
    {
      key: "student",
      label: "Student",
      render: (student) => (
        <span className="block min-w-40">
          <span className="block font-semibold text-text">{studentName(student)}</span>
          <span className="block text-xs text-text-muted">{student.admission_number || "No admission number"}</span>
        </span>
      ),
    },
    ...components.map((component) => ({
      key: component.id,
      label: `${component.name} / ${component.maximum_score}`,
      render: (student) => {
        const result = resultsByStudent[student.id];
        const part = result?.components?.find((item) => item.assessment_component_id === component.id);
        const storedScore = part?.score;
        const examinable = component.is_examinable !== false;
        const locked = Boolean(result && result.status !== "draft");
        if (isTmaManaged(part)) {
          return (
            <span className="inline-flex items-center gap-2 text-text-muted">
              <LockKeyhole aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
              <span>{storedScore ?? "–"} · Graded by TMA</span>
            </span>
          );
        }
        if (component.is_hybrid) {
          const cbtState = hybridCbtState(part);
          if (cbtState === "pending") return <span className="text-xs text-text-muted">Awaiting CBT sync</span>;
          return (
            <div className="space-y-1">
              <span className="block text-xs text-text-muted">
                CBT {part.cbt_score}/{part.cbt_maximum_score}
              </span>
              {cbtState === "full" ? (
                <span className="text-xs text-text-muted">Full CBT · no theory</span>
              ) : (
                <input
                  aria-label={`${studentName(student)} ${component.name} theory score`}
                  type="number" min="0" max={part.theory_maximum_score} step="0.01"
                  value={draftScores[scoreKey(student.id, component.id)] ?? part?.theory_score ?? ""}
                  disabled={locked || savingStudentId === student.id}
                  placeholder={`Theory / ${part.theory_maximum_score}`}
                  onChange={(event) => updateScore(student.id, component.id, event.target.value)}
                  className="h-9 w-full min-w-24 rounded-lg border border-border bg-background px-2 text-sm text-text disabled:bg-surface-muted disabled:text-text-muted"
                />
              )}
            </div>
          );
        }
        if (examinable) {
          return (
            <span className="inline-flex items-center gap-2 text-text-muted">
              <LockKeyhole aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />
              <span>{storedScore ?? "Awaiting score"}</span>
            </span>
          );
        }
        return (
          <input
            aria-label={`${studentName(student)} ${component.name} score, maximum ${component.maximum_score}`}
            type="number"
            min="0"
            max={component.maximum_score}
            step="0.01"
            value={draftScores[scoreKey(student.id, component.id)] ?? storedScore ?? ""}
            disabled={locked || savingStudentId === student.id}
            placeholder="Score"
            onChange={(event) => updateScore(student.id, component.id, event.target.value)}
            className="h-9 w-full min-w-20 rounded-lg border border-border bg-background px-3 text-sm text-text outline-none focus:border-primary focus:ring-2 focus:ring-primary/15 disabled:cursor-not-allowed disabled:bg-surface-muted disabled:text-text-muted md:w-24"
          />
        );
      },
    })),
    {
      key: "status",
      label: "Status",
      render: (student) => {
        const result = resultsByStudent[student.id];
        const status = result?.status || "draft";
        const readiness = resultReadiness(components, result);
        return (
          <span className="block space-y-1">
            {hasConflict(student.id) ? <span className="block text-xs text-error" role="status">
              A score changed or locked on the server. Unsaved:{" "}
              {components.filter((component) => scoreDraftConflict(drafts[scoreKey(student.id, component.id)]?.base, component, result))
                .map((component) => `${component.name}: ${drafts[scoreKey(student.id, component.id)].value || "blank"}`).join("; ")}.{" "}
              <button type="button" className="underline" onClick={() => discardConflicts(student.id)}>Use latest scores</button>
            </span> : null}
            <Badge variant={status === "draft" ? "info" : "default"}>{status}</Badge>
            {status === "draft" ? (
              <span className="block text-xs text-text-muted">
                {readiness.ready ? "Ready for admin review" : `Manual ${readiness.manualEntered}/${readiness.manualRequired} · Exam ${readiness.examEntered}/${readiness.examRequired}`}
              </span>
            ) : null}
          </span>
        );
      },
    },
    ...(showActions ? [{
      key: "actions",
      label: "Action",
      render: (student) => {
        const result = resultsByStudent[student.id];
        if (!editableResultComponents(components, result).length) return null;
        return (
          <Button
            size="sm"
            variant="outline"
            className="whitespace-nowrap"
            disabled={Boolean(savingStudentId) || hasConflict(student.id) || !hasUnsavedResultScores(student.id, components, draftScores, result)}
            aria-label={`Save scores for ${studentName(student)}`}
            onClick={() => saveStudent(student)}
          >
            <Save aria-hidden="true" className="mr-1.5 h-3.5 w-3.5" />
            {savingStudentId === student.id ? "Saving..." : "Save"}
          </Button>
        );
      },
    }] : []),
  ];

  if (loading) {
    return (
      <DashboardLayout role="teacher" title="Results">
        <LoadingState label="Loading grading workspace..." startup />
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout
      role="teacher"
      title="Results"
      description="Record teacher-managed assessment scores. Examinable components are locked because CBT or an administrator owns those scores."
    >
      <div className="space-y-4">
        {error ? (
          <div className="rounded-xl border border-error/30 bg-error-soft px-4 py-3 text-sm font-semibold text-error">
            {error}
          </div>
        ) : null}

        <Card className="p-4">
          <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_auto] md:items-end">
            <SelectField
              label="Class and subject"
              value={selectedAssignmentId}
              onChange={changeAssignment}
              disabled={Boolean(savingStudentId) || !assignments.length}
            >
              {assignments.map((assignment) => (
                <option key={assignment.id} value={assignment.id}>
                  {assignmentLabel(assignment)}
                </option>
              ))}
            </SelectField>
            <div className="flex flex-wrap gap-2 text-xs">
              {session ? <Badge variant="default">{session.name}</Badge> : null}
              {term ? <Badge variant="default">{term.name.replace(/_/g, " ")}</Badge> : null}
              {scheme ? <Badge variant="info">{scheme.name}</Badge> : null}
            </div>
          </div>
        </Card>

        {components.length ? (
          <div className="flex flex-wrap gap-2">
            {components.map((component) => (
              <Badge
                key={component.id}
                variant={component.is_examinable === false ? "success" : "default"}
              >
                {component.name} · {component.maximum_score} · {component.is_hybrid ? "CBT + theory" : component.is_examinable === false ? "Manual" : "CBT locked"}
              </Badge>
            ))}
          </div>
        ) : null}

        {rosterLoading ? (
          <FilterListFeedback updating label="Updating student scores…" />
        ) : !selectedAssignmentId ? (
          <EmptyState title="No subject assignment" description="You do not currently have a subject assignment available for result entry." />
        ) : !session || !term ? (
          <EmptyState title="No current academic context" description="A current session and term are required before recording scores." />
        ) : !components.length ? (
          <EmptyState title="No assessment components" description="An active assessment scheme with components is required to record scores." />
        ) : !students.length ? (
          <EmptyState title="No students" description="No students are available in this assignment roster." />
        ) : (
          <div className="space-y-3">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
              <label className="relative block w-full sm:max-w-sm">
                <Search aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-text-muted" />
                <input
                  type="search"
                  aria-label="Search students by name or admission number"
                  placeholder="Search students or admission number"
                  value={search}
                  onChange={(event) => { setSearch(event.target.value); remember({ assignmentId: selectedAssignmentId, search: event.target.value }); setPage(0); }}
                  className="input-base h-10 pl-9"
                />
              </label>
              <p className="text-sm text-text-muted">{filteredStudents.length} student{filteredStudents.length === 1 ? "" : "s"}</p>
            </div>
            <Table columns={columns} rows={visibleStudents} emptyText="No students match your search." />
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-xs text-text-muted">
                {showActions ? "Save changes to teacher-managed scores. Automatically graded scores are read only." : "No teacher-editable scores are available on this page."}
              </p>
              {filteredStudents.length > pageSize ? (
                <div className="flex items-center gap-3">
                  <Button variant="outline" size="sm" disabled={page === 0} onClick={() => setPage((current) => current - 1)}>Previous</Button>
                  <span className="text-xs text-text-muted">Page {page + 1} of {Math.ceil(filteredStudents.length / pageSize)}</span>
                  <Button variant="outline" size="sm" disabled={(page + 1) * pageSize >= filteredStudents.length} onClick={() => setPage((current) => current + 1)}>Next</Button>
                </div>
              ) : null}
            </div>
          </div>
        )}
      </div>
    </DashboardLayout>
  );
}

export default ResultsPage;
