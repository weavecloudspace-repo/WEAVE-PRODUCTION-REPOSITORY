import { useWorkspaceFilters } from "../../hooks/useWorkspaceFilters";
import { readFilterScope, replaceFilterScope } from "../../utils/workspaceFilters";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { reconcileAdminResultDraft } from "./academicResultDraft";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import { ArrowLeft, ClipboardList, LockKeyhole, Plus } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

import {
  loadAcademicResultPeriods,
  resolveAcademicResultPeriod,
  termForSession,
  termsForSession,
} from "./academicResultPeriods.js";
import { buildAssessmentMatrix, formatAssessmentCell } from "../../utils/assessmentMatrix";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import ResultLifecycleMenu from "./ResultLifecycleMenu";
import { useToast } from "../../hooks/useToast";
import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { curriculumService } from "../../services/curriculumService";
import { getErrorMessage } from "../../services/api";
import { isTmaManaged, tmaManagedComponentIds } from "../../utils/tmaManagedScores.js";
import { hybridCbtState } from "../../utils/hybridCbtState.js";
import { studentService } from "../../services/studentService";
import {
  Input,
  RecordList,
  SelectControl,
  WorkspacePanel,
} from "./AcademicWorkspacePrimitives";
import {
  assignmentsAvailableForEntry,
  buildAdminComponentScores,
  buildResultSubjectOptions,
  componentScoresForAssignment,
  currentAssignmentForResultEdit,
  loadClassTeacherAssignments,
} from "./resultEntryAvailability";

const PAGE_SIZE = 100;
const BLANK_FORM = {
  result_id: "",
  student_id: "",
  teacher_assignment_id: "",
  component_scores: {},
  hybrid_parts: {},
  tma_managed: new Set(),
  cbt_changes: {},
  correction_reasons: {},
};

const asItems = (response) =>
  Array.isArray(response)
    ? response
    : Array.isArray(response?.items)
      ? response.items
      : [];

const classLabel = (item) =>
  item?.display_name ||
  [item?.academic_level_name, item?.arm_label || item?.arm]
    .filter(Boolean)
    .join(" ") ||
  "Unnamed class";

const studentLabel = (item) =>
  `${[item?.first_name, item?.last_name].filter(Boolean).join(" ") || "Student"} · ${
    item?.admission_number || "No admission number"
  }`;

const assignmentLabel = (item) =>
  `${item?.subject_name || "Subject"} · ${
    item?.teacher_name || item?.teacher_staff_id || "Teacher"
  }`;

const readableTerm = (item) =>
  String(item?.display_name || item?.name || "No term").replaceAll("_", " ");

const statusTitle = (status) =>
  ({ submitted: "Submit result", approved: "Approve result", locked: "Lock result" })[
    status
  ] || "Confirm result action";

const statusDescription = (status, item) =>
  ({
    submitted: `Submit ${item.student_name || "this student's"} ${
      item.subject_name || "result"
    } for review?`,
    approved: `Approve ${item.student_name || "this student's"} ${
      item.subject_name || "result"
    }?`,
    locked: `Lock ${item.student_name || "this student's"} ${
      item.subject_name || "result"
    }? Locked results become final for reporting until explicitly reopened.`,
  })[status] || "Confirm this result lifecycle action.";

const badgeVariant = (status) => {
  if (status === "draft") return "warning";
  if (status === "locked") return "default";
  return "success";
};

function ResultsWorkspace({ activeTab, onContextChange }) {
  const { showSuccess, showError, showWarning } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const { saved, remember } = useWorkspaceFilters("admin-results");
  const scopeFields = ["class_id", "academic_session_id", "academic_term_id", "subject_id"];
  const [initialFilters] = useState(() => {
    const initial = readFilterScope(searchParams, activeTab === "overview" ? saved : {}, scopeFields);
    // Older links from TMA reconciliation can include an admission number.
    return { ...initial, search: searchParams.get("search") ?? initial.search };
  });
  const baselineLoaded = useRef(false);
  const [sessions, setSessions] = useState([]);
  const [terms, setTerms] = useState([]);
  const [classes, setClasses] = useState([]);
  const [assignments, setAssignments] = useState([]);
  const [assignmentLoading, setAssignmentLoading] = useState(false);
  const [assignmentError, setAssignmentError] = useState("");
  const [classSubjects, setClassSubjects] = useState([]);
  const [recordedSubjects, setRecordedSubjects] = useState([]);
  const [studentSubjects, setStudentSubjects] = useState([]);
  const [studentSubjectLoading, setStudentSubjectLoading] = useState(false);
  const [studentSubjectError, setStudentSubjectError] = useState("");
  const [students, setStudents] = useState([]);
  const [results, setResults] = useState([]);
  const [resultTotal, setResultTotal] = useState(0);
  const [resultPage, setResultPage] = useState(0);
  const [resultSearch, setResultSearch] = useState(initialFilters.search || "");
  const [appliedResultSearch, setAppliedResultSearch] = useState((initialFilters.search || "").trim());
  const resultsRequestVersion = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => setAppliedResultSearch(resultSearch.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [resultSearch]);
  const [assessmentConfig, setAssessmentConfig] = useState(null);
  const [entryResults, setEntryResults] = useState([]);
  const [entryResultsLoading, setEntryResultsLoading] = useState(false);
  const [entryResultsError, setEntryResultsError] = useState("");
  const [filters, setFilters] = useState({
    class_id: "",
    academic_session_id: "",
    academic_term_id: "",
    status: ["draft", "submitted", "approved", "locked"].includes(initialFilters.status) ? initialFilters.status : "",
    subject_id: "",
  });
  const [form, setForm] = useState(BLANK_FORM);
  const draftRefresh = useRef(null);
  const [pendingAction, setPendingAction] = useState(null);
  const [reopenTarget, setReopenTarget] = useState(null);
  const [reopenReason, setReopenReason] = useState("");
  const [saving, setSaving] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [settledResultsKey, setSettledResultsKey] = useState("");
  const settledResultsRef = useRef("");
  const [resultsListError, setResultsListError] = useState("");
  const [settledStudentClass, setSettledStudentClass] = useState("");
  const studentRequestVersion = useRef(0);
  const resultsKey = filters.class_id && filters.academic_session_id && filters.academic_term_id
    ? JSON.stringify([filters, resultPage, appliedResultSearch])
    : "";
  const resultsUpdating = Boolean(resultsKey && settledResultsKey !== resultsKey);
  const browsingResults = activeTab !== "entry";
  useDashboardStartupPending(
    loading || (!error && (browsingResults
      ? Boolean(resultsKey && settledResultsKey !== resultsKey)
      : Boolean(filters.class_id && settledStudentClass !== filters.class_id))),
    "Loading the results workspace...",
  );

  const selectView = useCallback(
    (view) => {
      const next = new URLSearchParams(searchParams);
      next.set("view", view);
      next.delete("tab");
      setSearchParams(next, { replace: true });
    },
    [searchParams, setSearchParams],
  );

  const resetForm = () => setForm(BLANK_FORM);

  const loadBase = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [{ sessions: nextSessions, terms: nextTerms }, classResponse, configResponse] =
        await Promise.all([
          loadAcademicResultPeriods(academicService),
          classService.getClasses({ limit: 100, activeOnly: true }),
          academicService.getActiveAssessmentScheme().catch(() => null),
        ]);

      const nextClasses = asItems(classResponse);
      const { session: currentSession, term: currentTerm } =
        resolveAcademicResultPeriod(nextSessions, nextTerms);

      setSessions(nextSessions);
      setTerms(nextTerms);
      setClasses(nextClasses);
      setAssessmentConfig(configResponse || null);
      const restoreInitialFilters = !baselineLoaded.current;
      baselineLoaded.current = true;
      setFilters((current) => {
        const requested = restoreInitialFilters ? initialFilters : current;
        const { session, term } = resolveAcademicResultPeriod(nextSessions, nextTerms, requested);
        const classId = nextClasses.some((item) => item.id === requested.class_id) ? requested.class_id : nextClasses[0]?.id || "";
        return {
          ...current,
          class_id: classId,
          subject_id: classId === requested.class_id ? requested.subject_id || "" : "",
          academic_session_id: session?.id || "",
          academic_term_id: term?.id || "",
        };
      });
      onContextChange?.({ currentSession, currentTerm });
    } catch (requestError) {
      const message = getErrorMessage(requestError, "Could not load results workspace.");
      setError(message);
      showError(message);
    } finally {
      setLoading(false);
    }
  }, [initialFilters, onContextChange, showError]);

  useEffect(() => {
    const classId = filters.class_id;
    const controller = new AbortController();
    setAssignments([]);
    setAssignmentError("");
    if (!classId) {
      setAssignmentLoading(false);
      return undefined;
    }
    setAssignmentLoading(true);
    loadClassTeacherAssignments(
      (params) => academicService.listTeacherAssignments(params, { signal: controller.signal }),
      classId,
    ).then((rows) => {
      if (!controller.signal.aborted) setAssignments(rows);
    }).catch((requestError) => {
      if (!controller.signal.aborted) {
        setAssignmentError(getErrorMessage(requestError, "Could not load class teacher assignments."));
        setAssignments([]);
      }
    }).finally(() => {
      if (!controller.signal.aborted) setAssignmentLoading(false);
    });
    return () => controller.abort();
  }, [filters.class_id, form.result_id]);

  useEffect(() => {
    let cancelled = false;
    const { class_id: classId, academic_session_id: sessionId, academic_term_id: termId } = filters;
    setClassSubjects([]);
    setRecordedSubjects([]);
    if (!classId || !sessionId || !termId) return undefined;

    Promise.allSettled([
      curriculumService.getResolvedClassSubjects(classId, termId),
      academicService.listResultSubjectOptions({
        class_id: classId,
        academic_session_id: sessionId,
        academic_term_id: termId,
      }),
    ]).then(([curriculum, recorded]) => {
      if (cancelled) return;
      if (curriculum.status === "fulfilled") setClassSubjects(asItems(curriculum.value));
      if (recorded.status === "fulfilled") setRecordedSubjects(asItems(recorded.value));
      if (curriculum.status === "rejected" && recorded.status === "rejected") {
        showError("Could not load subjects for the selected class and academic period.");
      }
    });
    return () => { cancelled = true; };
  }, [filters.class_id, filters.academic_session_id, filters.academic_term_id, showError]);

  useEffect(() => {
    let cancelled = false;
    const studentId = form.student_id;
    const termId = filters.academic_term_id;
    setStudentSubjects([]);
    setStudentSubjectError("");
    if (activeTab !== "entry" || form.result_id || !studentId || !termId) {
      setStudentSubjectLoading(false);
      return undefined;
    }
    setStudentSubjectLoading(true);
    curriculumService.getResolvedStudentSubjects(studentId, termId)
      .then((response) => {
        if (!cancelled) setStudentSubjects(asItems(response));
      })
      .catch((requestError) => {
        if (!cancelled) setStudentSubjectError(
          getErrorMessage(requestError, "Could not resolve student subject eligibility."),
        );
      })
      .finally(() => {
        if (!cancelled) setStudentSubjectLoading(false);
      });
    return () => { cancelled = true; };
  }, [activeTab, filters.academic_term_id, form.result_id, form.student_id]);

  const loadStudents = useCallback(async () => {
    const requestVersion = ++studentRequestVersion.current;
    if (!filters.class_id) {
      setStudents([]);
      return;
    }
    try {
      const response = await studentService.getAdminStudents({
        classId: filters.class_id,
        status: "active",
        limit: 100,
      });
      if (requestVersion === studentRequestVersion.current) setStudents(asItems(response));
    } catch (requestError) {
      if (requestVersion !== studentRequestVersion.current) return;
      setStudents([]);
      showError(getErrorMessage(requestError, "Could not load students for this class."));
    } finally {
      if (requestVersion === studentRequestVersion.current) setSettledStudentClass(filters.class_id);
    }
  }, [filters.class_id, showError]);

  const fetchResults = useCallback(async ({ quiet = false, signal } = {}) => {
    const backgroundRefresh = quiet && settledResultsRef.current === resultsKey;
    if (!backgroundRefresh) setResultsListError("");
    const requestVersion = ++resultsRequestVersion.current;
    if (!filters.class_id || !filters.academic_session_id || !filters.academic_term_id) {
      setResults([]);
      setResultTotal(0);
      return;
    }
    try {
      const response = await academicService.listAdminResults({
        class_id: filters.class_id,
        academic_session_id: filters.academic_session_id,
        academic_term_id: filters.academic_term_id,
        status: filters.status || undefined,
        subject_id: filters.subject_id || undefined,
        search: appliedResultSearch || undefined,
        skip: resultPage * PAGE_SIZE,
        limit: PAGE_SIZE,
      }, { signal });
      if (signal?.aborted || requestVersion !== resultsRequestVersion.current) return;
      setResults(asItems(response));
      setResultTotal(Number(response?.total || 0));
    } catch (requestError) {
      if (signal?.aborted || requestVersion !== resultsRequestVersion.current || backgroundRefresh) return;
      setResults([]);
      setResultTotal(0);
      setResultsListError(getErrorMessage(requestError, "Could not load results."));
    } finally {
      if (!signal?.aborted && requestVersion === resultsRequestVersion.current) {
        settledResultsRef.current = resultsKey;
        setSettledResultsKey(resultsKey);
      }
    }
  }, [filters, resultPage, appliedResultSearch, resultsKey]);
  const loadResults = useAcademicRequestQueue(resultsKey, fetchResults);

  const draftKey = JSON.stringify([activeTab, filters.class_id, filters.academic_session_id,
    filters.academic_term_id, form.student_id, form.teacher_assignment_id]);
  const draftSaveGeneration = useRef(0);
  useLayoutEffect(() => {
    draftSaveGeneration.current += 1;
    return () => { draftSaveGeneration.current += 1; };
  }, [draftKey]);
  useEffect(() => () => draftRefresh.current?.abort(), [draftKey]);

  const refreshEntryDraft = useAcademicRequestQueue(draftKey, async ({ controller, quiet }) => {
    if (!form.student_id || !form.teacher_assignment_id || (quiet && saving)) return;
    draftRefresh.current = controller;
    const assignment = assignments.find((item) => item.id === form.teacher_assignment_id);
    const subjectId = assignment?.subject_id ?? form.serverResult?.subject_id;
    const curriculumId = assignment?.curriculum_subject_id ?? form.serverResult?.curriculum_subject_id;
    await academicService.listAdminResults({
      student_id: form.student_id,
      ...(subjectId ? { subject_id: subjectId } : { teacher_assignment_id: form.teacher_assignment_id }),
      class_id: filters.class_id,
      academic_session_id: filters.academic_session_id,
      academic_term_id: filters.academic_term_id,
      limit: subjectId ? PAGE_SIZE : 1,
    }, { signal: controller.signal }).then((response) => {
      if (controller.signal.aborted) return;
      const latest = asItems(response).find((item) => !curriculumId || item.curriculum_subject_id === curriculumId);
      setForm((current) => current.student_id === form.student_id &&
        current.teacher_assignment_id === form.teacher_assignment_id
        ? reconcileAdminResultDraft(current, latest || null) : current);
    }).catch(() => {});
  });

  useAcademicRealtime({
    enabled: Boolean(filters.class_id && filters.academic_term_id && ["overview", "entry"].includes(activeTab)),
    domains: ["results"],
    classId: filters.class_id,
    termId: filters.academic_term_id,
    studentId: activeTab === "entry" ? form.student_id : undefined,
  }, () => {
    if (activeTab === "overview") return void loadResults({ quiet: true });
    if (!saving) void refreshEntryDraft({ quiet: true });
  });

  useEffect(() => {
    loadBase();
  }, [loadBase]);

  useEffect(() => {
    loadStudents();
    return () => { studentRequestVersion.current += 1; };
  }, [loadStudents]);

  useEffect(() => {
    loadResults();
    return () => { resultsRequestVersion.current += 1; };
  }, [loadResults]);

  useEffect(() => {
    setPendingAction(null);
    setReopenTarget(null);
    setReopenReason("");
    if (activeTab !== "entry") resetForm();
  }, [activeTab]);

  useEffect(() => {
    let cancelled = false;
    if (
      activeTab !== "entry" ||
      form.result_id ||
      !form.student_id ||
      !filters.class_id ||
      !filters.academic_session_id ||
      !filters.academic_term_id
    ) {
      setEntryResults([]);
      setEntryResultsError("");
      setEntryResultsLoading(false);
      return undefined;
    }

    const loadEntryResults = async () => {
      setEntryResults([]);
      setEntryResultsError("");
      setEntryResultsLoading(true);
      try {
        const params = {
          student_id: form.student_id,
          class_id: filters.class_id,
          academic_session_id: filters.academic_session_id,
          academic_term_id: filters.academic_term_id,
          limit: PAGE_SIZE,
        };
        const firstPage = await academicService.listAdminResults({ ...params, skip: 0 });
        const rows = asItems(firstPage);
        const total = Number(firstPage?.total || rows.length);
        for (let skip = PAGE_SIZE; skip < total; skip += PAGE_SIZE) {
          const page = await academicService.listAdminResults({ ...params, skip });
          rows.push(...asItems(page));
        }
        if (!cancelled) setEntryResults(rows);
      } catch (requestError) {
        if (!cancelled) {
          setEntryResults([]);
          setEntryResultsError(
            getErrorMessage(
              requestError,
              "Could not determine which subjects still need scores.",
            ),
          );
        }
      } finally {
        if (!cancelled) setEntryResultsLoading(false);
      }
    };

    loadEntryResults();
    return () => {
      cancelled = true;
    };
  }, [
    activeTab,
    filters.academic_session_id,
    filters.academic_term_id,
    filters.class_id,
    form.result_id,
    form.student_id,
  ]);

  const selectedSession = sessions.find((item) => item.id === filters.academic_session_id);
  const selectedTerm = terms.find((item) => item.id === filters.academic_term_id);
  const periodEditable = Boolean(
    selectedSession?.status === "open" &&
      selectedSession?.is_current &&
      selectedTerm?.status === "open" &&
      selectedTerm?.is_current &&
      selectedTerm?.academic_session_id === selectedSession?.id,
  );
  const limitsConfigured = Boolean(
    assessmentConfig?.is_configured && assessmentConfig?.components?.length,
  );

  const sessionOptions = useMemo(
    () => sessions.map((item) => ({ value: item.id, label: item.name })),
    [sessions],
  );
  const termOptions = useMemo(
    () =>
      termsForSession(terms, filters.academic_session_id)
        .map((item) => ({ value: item.id, label: readableTerm(item) })),
    [filters.academic_session_id, terms],
  );
  const classOptions = useMemo(
    () => classes.map((item) => ({ value: item.id, label: classLabel(item) })),
    [classes],
  );
  const editAssignment = form.result_id && !assignmentLoading && !assignmentError
    ? currentAssignmentForResultEdit(assignments, form.serverResult, filters)
    : null;
  const entryAssignmentId = form.result_id ? editAssignment?.id || "" : form.teacher_assignment_id;
  const assignmentOptions = useMemo(() => {
    if (form.result_id) {
      return editAssignment
        ? [{ value: editAssignment.id, label: assignmentLabel(editAssignment) }]
        : [];
    }
    if (!form.student_id || entryResultsLoading || entryResultsError ||
        studentSubjectLoading || studentSubjectError || assignmentLoading || assignmentError) {
      return [];
    }
    const available = new Set(
      assignmentsAvailableForEntry(assignments, entryResults, filters.class_id)
        .map((item) => item.id),
    );
    const byCurriculum = new Map(
      assignments.map((item) => [item.curriculum_subject_id, item]),
    );
    return studentSubjects.flatMap((subject) => {
      const assignment = byCurriculum.get(subject.curriculum_subject_id);
      const label = subject.subject_name || subject.subject_code || "Subject";
      if (!assignment) return [{
        value: `unassigned:${subject.curriculum_subject_id}`,
        label: `${label} · No active teacher assignment`,
        disabled: true,
      }];
      if (!available.has(assignment.id)) return [];
      return [{ value: assignment.id, label: assignmentLabel(assignment) }];
    }).sort((a, b) => a.label.localeCompare(b.label));
  }, [
    assignments, assignmentError, assignmentLoading, editAssignment,
    entryResults, entryResultsError, entryResultsLoading,
    filters.class_id, form.result_id, form.student_id,
    studentSubjects, studentSubjectError, studentSubjectLoading,
  ]);
  const studentOptions = useMemo(
    () => students.map((item) => ({ value: item.id, label: studentLabel(item) })),
    [students],
  );
  const subjectOptions = useMemo(
    () => buildResultSubjectOptions(classSubjects, recordedSubjects),
    [classSubjects, recordedSubjects],
  );

  const scoreTotal = (assessmentConfig?.components || []).reduce(
    (sum, component) => sum +
      (Number(form.component_scores?.[component.id]) || 0) +
      (component.is_hybrid ? (Number(form.cbt_changes?.[component.id] ?? form.hybrid_parts?.[component.id]?.cbt_score) || 0) : 0),
    0,
  );
  const totalMaximum = limitsConfigured ? Number(assessmentConfig.total_maximum_score) : null;

  const updateFilters = (patch) => {
    if (activeTab === "overview") {
      remember({ ...filters, search: resultSearch, ...patch });
      replaceFilterScope(searchParams, setSearchParams, scopeFields, patch);
    }
    resultsRequestVersion.current++;
    setPendingAction(null);
    setReopenTarget(null);
    setReopenReason("");
    if ("class_id" in patch || "academic_session_id" in patch || "academic_term_id" in patch) {
      draftRefresh.current?.abort();
    }
    setResultPage(0);
    setFilters((current) => ({ ...current, ...patch }));
    resetForm();
    setStudentSubjects([]);
    setStudentSubjectError("");
  };

  const validateScores = () => {
    if (!limitsConfigured) {
      showWarning("Configure and activate an assessment scheme before entering scores.");
      return false;
    }
    for (const component of assessmentConfig.components) {
      if (form.tma_managed.has(component.id)) continue;
      const part = form.hybrid_parts?.[component.id];
      const maximum = component.is_hybrid && part ? Number(part.theory_maximum_score) : Number(component.maximum_score);
      const value = form.component_scores?.[component.id];
      if (value !== "" && value != null && (Number(value) < 0 || Number(value) > maximum)) {
        showWarning(`${component.name} must be between 0 and ${maximum}.`);
        return false;
      }
      if (component.is_hybrid && part?.cbt_score != null) {
        const corrected = form.cbt_changes?.[component.id];
        if (corrected !== undefined && (corrected === "" || Number(corrected) < 0 || Number(corrected) > Number(part.cbt_maximum_score))) {
          showWarning("Corrected CBT score exceeds its allocated maximum.");
          return false;
        }
        if (corrected !== undefined && Number(corrected) !== Number(part.cbt_score) &&
            !form.correction_reasons?.[component.id]?.trim()) {
          showWarning("Enter a reason for the CBT score correction.");
          return false;
        }
      }
    }
    return true;
  };

  const saveDraft = async ({ addMore = false } = {}) => {
    if (saving || form.conflictBlocked || form.conflicts?.length) return;
    draftRefresh.current?.abort();
    if (!periodEditable) {
      showWarning("Results can only be edited in the current open session and term.");
      return;
    }
    if (!form.student_id || !entryAssignmentId || !validateScores()) {
      if (!form.student_id || !entryAssignmentId) {
        showWarning("Select a student and subject assignment.");
      }
      return;
    }
    const generation = ++draftSaveGeneration.current;
    setSaving("result");
    try {
      const savedResult = await academicService.saveAdminResult({
        student_id: form.student_id,
        teacher_assignment_id: entryAssignmentId,
        academic_session_id: filters.academic_session_id,
        academic_term_id: filters.academic_term_id,
        component_scores: buildAdminComponentScores(assessmentConfig.components, form),
        expected_updated_at: form.serverResult?.updated_at ?? null,
        status: "draft",
      });
      if (generation !== draftSaveGeneration.current) return;
      showSuccess(form.result_id ? "Draft result updated." : "Draft result created.");
      await loadResults();
      if (generation !== draftSaveGeneration.current) return;
      if (addMore && !form.result_id) {
        setEntryResults((current) => [
          savedResult,
          ...current.filter((item) => item.id !== savedResult.id),
        ]);
        setForm({ ...BLANK_FORM, student_id: form.student_id });
      } else {
        resetForm();
        selectView("overview");
      }
    } catch (requestError) {
      showError(getErrorMessage(requestError, "Could not save result draft."));
      if (generation === draftSaveGeneration.current &&
          requestError?.response?.data?.conflict_code === "result_version_mismatch") {
        setForm((current) => current.student_id === form.student_id &&
          current.teacher_assignment_id === form.teacher_assignment_id
          ? { ...current, conflictBlocked: true } : current);
        refreshEntryDraft();
      }
    } finally {
      setSaving("");
    }
  };

  const editResult = (item) => {
    setAssignmentLoading(true);
    setForm({
      result_id: item.id,
      serverResult: item,
      student_id: item.student_id || "",
      teacher_assignment_id: item.teacher_assignment_id || "",
      component_scores: Object.fromEntries(
        (item.components || []).map((component) => [
          component.assessment_component_id,
          component.is_hybrid ? (component.theory_score ?? "") : (component.score ?? ""),
        ]),
      ),
      tma_managed: tmaManagedComponentIds(item),
      hybrid_parts: Object.fromEntries(
        (item.components || []).filter((component) => component.is_hybrid && component.cbt_score != null)
          .map((component) => [component.assessment_component_id, component]),
      ),
      cbt_changes: {},
      correction_reasons: {},
    });
    selectView("entry");
  };

  const executeLifecycleAction = async () => {
    if (!pendingAction) return;
    const { item, status } = pendingAction;
    setSaving(item.id);
    try {
      await academicService.updateResultStatus(item.id, { status });
      showSuccess(`Result moved to ${status}.`);
      setPendingAction(null);
      await loadResults();
    } catch (requestError) {
      showError(getErrorMessage(requestError, "Could not update result status."));
    } finally {
      setSaving("");
    }
  };

  const reopenResult = async () => {
    if (!reopenTarget || reopenReason.trim().length < 3) return;
    setSaving(reopenTarget.id);
    try {
      await academicService.reopenResult(reopenTarget.id, { reason: reopenReason.trim() });
      showSuccess("Result returned to draft for correction.");
      setReopenTarget(null);
      setReopenReason("");
      await loadResults();
    } catch (requestError) {
      showError(getErrorMessage(requestError, "Could not return result to draft."));
    } finally {
      setSaving("");
    }
  };

  const rowActions = (item) => (
    <ResultLifecycleMenu
      item={item}
      periodEditable={periodEditable}
      busy={Boolean(saving)}
      onEdit={() => editResult(item)}
      onTransition={(status) => setPendingAction({ item, status })}
      onReturnToDraft={() => {
        setReopenTarget(item);
        setReopenReason("");
      }}
    />
  );

  const contextSelectors = (
    <div className="grid gap-3 rounded-xl border border-border/70 bg-surface px-4 py-4 sm:grid-cols-3">
      <SelectControl
        label="Class"
        value={filters.class_id}
        onChange={(value) => updateFilters({ class_id: value, subject_id: "" })}
        options={classOptions}
        disabled={saving === "result" || Boolean(form.result_id)}
        required
      />
      <SelectControl
        label="Academic session"
        value={filters.academic_session_id}
        onChange={(value) => {
          const nextTerm = termForSession(terms, value);
          updateFilters({ academic_session_id: value, academic_term_id: nextTerm?.id || "" });
        }}
        options={sessionOptions}
        disabled={saving === "result" || Boolean(form.result_id)}
        required
      />
      <SelectControl
        label="Academic term"
        value={filters.academic_term_id}
        onChange={(value) => updateFilters({ academic_term_id: value })}
        options={termOptions}
        disabled={saving === "result" || Boolean(form.result_id)}
        required
      />
    </div>
  );

  if (error && !loading) {
    return (
      <WorkspacePanel title="Results unavailable">
        <p className="text-sm text-error">{error}</p>
        <Button type="button" className="mt-4" onClick={loadBase}>Retry</Button>
      </WorkspacePanel>
    );
  }

  if (activeTab === "entry") {
    return (
      <div className="space-y-4">
        {contextSelectors}
        <WorkspacePanel
          title={form.result_id ? "Edit draft result" : "Create result"}
          description="The class, session and term are selected inside this creation flow. It does not depend on the Academic Hub overview context."
          actions={
            <Button type="button" variant="outline" onClick={() => { resetForm(); selectView("overview"); }}>
              <ArrowLeft className="h-4 w-4" /> Back to results
            </Button>
          }
        >
          {!periodEditable ? (
            <p className="mb-3 rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-sm text-warning">
              The selected period is read-only. Result entry requires the current open session and term.
            </p>
          ) : null}
          {!limitsConfigured ? (
            <p className="mb-3 rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-sm text-warning">
              No assessment scheme is active. Configure Grading → Assessment Scheme before entering scores.
            </p>
          ) : null}
          <div className="space-y-4">
            <div className="grid gap-3 sm:grid-cols-2">
              <SelectControl
                label="Student"
                value={form.student_id}
                onChange={(value) => {
                  setEntryResults([]);
                  setEntryResultsError("");
                  setEntryResultsLoading(Boolean(value));
                  setStudentSubjects([]);
                  setStudentSubjectError("");
                  setStudentSubjectLoading(Boolean(value));
                  setForm((current) => ({
                    ...current,
                    student_id: value,
                    serverResult: null,
                    conflicts: [],
                    conflictBlocked: false,
                    serverAppeared: false,
                    teacher_assignment_id: "",
                    component_scores: {},
                    hybrid_parts: {},
                    tma_managed: new Set(),
                    cbt_changes: {},
                    correction_reasons: {},
                  }));
                }}
                options={studentOptions}
                disabled={saving === "result" || !periodEditable || !limitsConfigured || Boolean(form.result_id)}
                required
              />
              <SelectControl
                label="Subject assignment"
                value={entryAssignmentId}
                onChange={(value) => {
                  const assignment = assignments.find((item) => item.id === value);
                  const prior = entryResults.find((item) => item.curriculum_subject_id === assignment?.curriculum_subject_id);
                  setForm((current) => ({
                    ...current,
                    teacher_assignment_id: value,
                    serverResult: prior || null,
                    conflicts: [],
                    conflictBlocked: false,
                    serverAppeared: false,
                    component_scores: prior ? Object.fromEntries((prior.components || []).map((part) => [
                      part.assessment_component_id, part.is_hybrid ? (part.theory_score ?? "") : (part.score ?? ""),
                    ])) : componentScoresForAssignment(entryResults, assignment),
                    tma_managed: tmaManagedComponentIds(prior),
                    hybrid_parts: prior ? Object.fromEntries((prior.components || [])
                      .filter((part) => part.is_hybrid && part.cbt_score != null)
                      .map((part) => [part.assessment_component_id, part])) : {},
                    cbt_changes: {},
                    correction_reasons: {},
                  }));
                }}
                options={assignmentOptions}
                placeholder={
                  !form.student_id
                    ? "Select a student first"
                    : entryResultsLoading || studentSubjectLoading || assignmentLoading
                      ? "Checking subject availability..."
                      : entryResultsError || studentSubjectError || assignmentError
                        ? "Subject availability unavailable"
                        : assignmentOptions.length
                          ? "Select unfinished subject"
                          : "No eligible subjects available"
                }
                disabled={
                  saving === "result" ||
                  !periodEditable ||
                  !limitsConfigured ||
                  Boolean(form.result_id) ||
                  !form.student_id ||
                  entryResultsLoading ||
                  studentSubjectLoading ||
                  assignmentLoading ||
                  Boolean(entryResultsError) ||
                  Boolean(studentSubjectError) ||
                  Boolean(assignmentError)
                }
                required
              />
            </div>
            {entryResultsError || studentSubjectError || assignmentError ? (
              <p className="rounded-xl border border-error/30 bg-error-soft px-4 py-3 text-sm text-error">
                {entryResultsError || studentSubjectError || assignmentError} Refresh the page before entering another result.
              </p>
            ) : null}
            {form.result_id && !assignmentLoading && !assignmentError && !editAssignment && periodEditable ? (
              <p role="status" className="rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-sm text-warning">
                No matching current teacher assignment was found for this result. Check the class’s
                subject assignment and reopen this draft. The saved marks haven’t changed.
              </p>
            ) : null}
            {!form.result_id && form.student_id && !entryResultsLoading && !entryResultsError ? (
              <p className="text-sm text-text-muted">
                Subjects with every assessment component filled are hidden here. Subjects without
                an active teacher assignment are shown as unavailable. Use Back to results to
                edit or reopen an existing result deliberately.
              </p>
            ) : null}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {(assessmentConfig?.components || []).map((component) => {
                const part = form.hybrid_parts?.[component.id];
                if (form.tma_managed.has(component.id)) return (
                  <div key={component.id} className="space-y-2 rounded-lg border border-border p-3">
                    <p className="text-sm font-medium text-text">{component.name} · {form.component_scores?.[component.id] ?? "–"} / {component.maximum_score}</p>
                    <p className="inline-flex items-center gap-2 text-xs text-text-muted">
                      <LockKeyhole aria-hidden="true" className="h-3.5 w-3.5 shrink-0" /> Graded by TMA
                    </p>
                  </div>
                );
                const cbtState = hybridCbtState(part);
                if (component.is_hybrid) return (
                  <div key={component.id} className="space-y-2 rounded-lg border border-border p-3">
                    <p className="text-sm font-medium text-text">{component.name} · Hybrid / {component.maximum_score}</p>
                    {cbtState === "pending" ? (
                      <p className="text-xs text-text-muted">Awaiting student's CBT score synchronization</p>
                    ) : (
                      <>
                        <Input label={`CBT (0–${part.cbt_maximum_score})`} type="number" min="0"
                          max={part.cbt_maximum_score} step="0.01"
                          value={form.cbt_changes?.[component.id] ?? part.cbt_score}
                          disabled={saving === "result" || !periodEditable || !limitsConfigured}
                          onChange={(event) => setForm((current) => ({
                            ...current, cbt_changes: { ...current.cbt_changes, [component.id]: event.target.value },
                          }))} />
                        {form.cbt_changes?.[component.id] !== undefined &&
                          Number(form.cbt_changes[component.id]) !== Number(part.cbt_score) ? (
                          <Input label="Reason for CBT correction" value={form.correction_reasons?.[component.id] || ""}
                            disabled={saving === "result" || !periodEditable || !limitsConfigured}
                            onChange={(event) => setForm((current) => ({
                              ...current, correction_reasons: { ...current.correction_reasons, [component.id]: event.target.value },
                            }))} />
                        ) : null}
                        {cbtState === "split" ? (
                          <Input label={`Theory (0–${part.theory_maximum_score})`} type="number"
                            min="0" max={part.theory_maximum_score} step="0.01"
                            value={form.component_scores?.[component.id] ?? ""}
                            disabled={saving === "result" || !periodEditable || !limitsConfigured}
                            onChange={(event) => setForm((current) => ({
                              ...current, component_scores: { ...current.component_scores, [component.id]: event.target.value },
                            }))} />
                        ) : <p className="text-xs text-text-muted">Full CBT allocation; no theory entry.</p>}
                      </>
                    )}
                  </div>
                );
                return (
                  <Input key={component.id} label={`${component.name} (0–${component.maximum_score})`}
                    type="number" min="0" max={component.maximum_score}
                    value={form.component_scores?.[component.id] ?? ""}
                    disabled={saving === "result" || !periodEditable || !limitsConfigured}
                    onChange={(event) => setForm((current) => ({
                      ...current, component_scores: { ...current.component_scores, [component.id]: event.target.value },
                    }))} />
                );
              })}
            </div>
            {form.conflictBlocked || form.conflicts?.length ? (
              <p role="status" className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm text-text">
                Scores changed or were locked on the server. Your entries are kept here, but cannot be saved over the new record.
                Copy any entries you need, then reopen the result to review the latest version.
              </p>
            ) : null}
            <div className="rounded-xl border border-border/70 bg-surface-muted/30 px-3 py-2 text-sm text-text-muted">
              Combined score: <span className="font-semibold text-text">{scoreTotal}</span>
              {totalMaximum != null ? ` / ${totalMaximum}` : ""}
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                disabled={!periodEditable || !limitsConfigured || saving === "result" || form.conflictBlocked || Boolean(form.conflicts?.length) || Boolean(form.result_id && !editAssignment)}
                onClick={() => saveDraft({ addMore: false })}
              >
                {saving === "result"
                  ? "Saving..."
                  : form.result_id
                    ? "Update & Exit"
                    : "Create & Exit"}
              </Button>
              {!form.result_id ? (
                <Button
                  type="button"
                  variant="outline"
                  disabled={!periodEditable || !limitsConfigured || saving === "result" || form.conflictBlocked || Boolean(form.conflicts?.length)}
                  onClick={() => saveDraft({ addMore: true })}
                >
                  Create & Add More
                </Button>
              ) : (
                <Button type="button" variant="outline" onClick={resetForm}>Cancel edit</Button>
              )}
            </div>
          </div>
        </WorkspacePanel>
      </div>
    );
  }

  return (
    <>
      <div className="mb-4 grid gap-3 rounded-xl border border-border/70 bg-surface px-4 py-4 sm:grid-cols-2 xl:grid-cols-5">
        <SelectControl label="Class" value={filters.class_id} onChange={(value) => updateFilters({ class_id: value, subject_id: "" })} options={classOptions} required />
        <SelectControl
          label="Academic session"
          value={filters.academic_session_id}
          onChange={(value) => {
            const nextTerm = termForSession(terms, value);
            updateFilters({ academic_session_id: value, academic_term_id: nextTerm?.id || "" });
          }}
          options={sessionOptions}
          required
        />
        <SelectControl label="Academic term" value={filters.academic_term_id} onChange={(value) => updateFilters({ academic_term_id: value })} options={termOptions} required />
        <SelectControl label="Subject" value={filters.subject_id} onChange={(value) => updateFilters({ subject_id: value })} options={subjectOptions} placeholder="All subjects" clearable />
        <SelectControl
          label="Lifecycle"
          value={filters.status}
          onChange={(value) => updateFilters({ status: value })}
          options={[
            { value: "draft", label: "Draft" },
            { value: "submitted", label: "Submitted" },
            { value: "approved", label: "Approved" },
            { value: "locked", label: "Locked" },
          ]}
          placeholder="All lifecycle states"
          clearable
        />
      </div>

      {!periodEditable ? (
        <div className="mb-4 rounded-xl border border-warning/30 bg-warning-soft px-4 py-3 text-sm text-warning">
          This academic period is read-only. Historical results remain visible, but lifecycle changes are disabled.
        </div>
      ) : null}

      <RecordList
        title={`Results${loading || resultsUpdating ? "" : ` (${resultTotal})`}`}
        description="Review each result and use the actions menu to advance its lifecycle or return it to draft for corrections."
        actions={
          <Button type="button" disabled={!limitsConfigured} onClick={() => { resetForm(); selectView("entry"); }}>
            <Plus className="h-4 w-4" /> Create result
          </Button>
        }
        items={results}
        searchValue={resultSearch}
        onSearchChange={(value) => { setResultPage(0); setResultSearch(value); remember({ ...filters, search: value }); replaceFilterScope(searchParams, setSearchParams, [], {}, { removeSearch: true }); }}
        loading={loading}
        updating={resultsUpdating}
        updateLabel="Updating results…"
        error={resultsUpdating ? "" : resultsListError}
        onRetry={() => {
          settledResultsRef.current = "";
          setSettledResultsKey("");
          void loadResults();
        }}
        emptyIcon={ClipboardList}
        emptyTitle="No results found"
        emptyDescription="No result records match the selected class, period, subject and lifecycle filters."
        recordLabel="Student result"
        detailsLabel="Score"
        renderTitle={(item) => item.student_name || item.admission_number || "Student"}
        renderMeta={(item) => item.subject_name || item.subject_code || "Subject"}
        renderDescription={(item) =>
          `Total ${item.total_score ?? "–"}${
            item.maximum_score != null ? `/${item.maximum_score}` : ""
          } · Grade ${item.grade || "Pending"}`
        }
        renderStatus={(item) => item.status}
        renderActions={rowActions}
        renderInspector={(item, updating) => <ResultInspector item={item} actions={updating ? null : rowActions(item)} />}
      />

      <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-text-muted">{!resultsUpdating && !resultsListError ? `Showing ${results.length} of ${resultTotal} results` : ""}</p>
        <div className="flex gap-2">
          <Button type="button" size="small" variant="outline" disabled={resultPage === 0 || loading || resultsUpdating || Boolean(resultsListError)} onClick={() => setResultPage((value) => Math.max(0, value - 1))}>Previous</Button>
          <Button type="button" size="small" variant="outline" disabled={(resultPage + 1) * PAGE_SIZE >= resultTotal || loading || resultsUpdating || Boolean(resultsListError)} onClick={() => setResultPage((value) => value + 1)}>Next</Button>
        </div>
      </div>

      <Modal
        open={Boolean(pendingAction)}
        title={pendingAction ? statusTitle(pendingAction.status) : "Confirm result action"}
        description={pendingAction ? statusDescription(pendingAction.status, pendingAction.item) : ""}
        onClose={saving ? undefined : () => setPendingAction(null)}
        footer={
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={Boolean(saving)} onClick={() => setPendingAction(null)}>Cancel</Button>
            <Button type="button" variant={pendingAction?.status === "locked" ? "danger" : "primary"} disabled={Boolean(saving)} onClick={executeLifecycleAction}>
              {saving ? "Saving..." : pendingAction ? statusTitle(pendingAction.status) : "Confirm"}
            </Button>
          </div>
        }
      />

      <Modal
        open={Boolean(reopenTarget)}
        title={reopenTarget?.status === "locked" ? "Reopen locked result" : "Return result to draft"}
        description={reopenTarget?.status === "locked"
          ? "Reopening this locked result returns it to draft and marks generated reports outdated. Published evidence is preserved. An audit reason is required."
          : "This result will return to draft for corrections. Submission and approval metadata will be reset, and the reason will be recorded in the audit history."
        }
        onClose={saving ? undefined : () => setReopenTarget(null)}
        footer={
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" disabled={Boolean(saving)} onClick={() => setReopenTarget(null)}>Cancel</Button>
            <Button type="button" variant="danger" disabled={Boolean(saving) || reopenReason.trim().length < 3} onClick={reopenResult}>
              {saving ? "Updating..." : "Return to draft"}
            </Button>
          </div>
        }
      >
        <Input label="Audit reason" value={reopenReason} onChange={(event) => setReopenReason(event.target.value)} minLength={3} maxLength={500} required />
      </Modal>
    </>
  );
}

function renderInspectorAssessment(cell) {
  const { component } = cell;
  const showHybridParts = component.is_hybrid && component.cbt_score != null;
  return (
    <>
      <span className="font-semibold">{formatAssessmentCell(cell)}</span>
      {showHybridParts ? (
        <>
          <span className="mt-1 block text-xs text-text-muted">
            CBT: {formatAssessmentCell({ score: component.cbt_score, maximum: component.cbt_maximum_score })}
          </span>
          {component.theory_maximum_score > 0 ? (
            <span className="mt-1 block text-xs text-text-muted">
              Theory: {formatAssessmentCell({ score: component.theory_score, maximum: component.theory_maximum_score })}
            </span>
          ) : null}
        </>
      ) : null}
      {isTmaManaged(component) ? (
        <span className="mt-1 block text-xs text-text-muted">Graded by TMA</span>
      ) : null}
    </>
  );
}

function InspectorScoreRow({ label, children }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)] items-start gap-3 px-3 py-2.5 sm:px-4">
      <dt className="min-w-0 break-words font-medium text-text-muted">{label}</dt>
      <dd className="min-w-0 break-words text-right tabular-nums text-text">{children}</dd>
    </div>
  );
}

function ResultInspector({ item, actions }) {
  const { columns, rows } = buildAssessmentMatrix([item]);

  return (
    <div className="overflow-hidden rounded-xl border border-border/70 bg-surface">
      <div className="border-b border-border/70 p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="font-semibold text-text">{item.student_name || item.admission_number || "Student"}</p>
            <p className="mt-1 text-xs text-text-muted">{item.subject_name || item.subject_code || "Subject"}</p>
          </div>
          <Badge variant={badgeVariant(item.status)}>{item.status}</Badge>
        </div>
      </div>
      <div className="divide-y divide-border/70">
        <section className="p-4">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-text-faint">Scores</p>
          <dl className="mt-3 min-w-0 divide-y divide-border/70 rounded-lg border border-border/70 text-sm">
            {columns.map(({ key, label }, index) => (
              <InspectorScoreRow key={key} label={label}>
                {renderInspectorAssessment(rows[0].cells[index])}
              </InspectorScoreRow>
            ))}
            <InspectorScoreRow label="Total">
              <span className="font-semibold">
                {formatAssessmentCell({ score: item.total_score, maximum: item.maximum_score })}
              </span>
            </InspectorScoreRow>
            <InspectorScoreRow label="Grade">{item.grade || "Pending"}</InspectorScoreRow>
          </dl>
        </section>
        <section className="p-4">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-text-faint">Actions</p>
          <div className="mt-3 flex flex-wrap gap-2">{actions}</div>
        </section>
      </div>
    </div>
  );
}

export default ResultsWorkspace;
