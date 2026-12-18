import { useWorkspaceFilters } from "../../hooks/useWorkspaceFilters";
import { readFilterScope, replaceFilterScope } from "../../utils/workspaceFilters";
import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import {
  ArrowLeft,
  CheckCircle2,
  FilePlus2,
  FileText,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { commentDraft, draftCommentUpdate, selectedCommentTemplate } from "./principalComment.js";
import ReportCardStudentSearch from "./ReportCardStudentSearch";
import ReportCardActionMenu from "./ReportCardActionMenu";
import { reportCardActionOptions, reportCardDisplayStatus } from "./reportCardActionOptions.js";

import {
  loadAcademicResultPeriods,
  resolveAcademicResultPeriod,
  termForSession,
  termsForSession,
} from "./academicResultPeriods.js";
import Badge from "../../components/ui/Badge";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import ReportCardPreview from "../../components/shared/ReportCardPreview";
import useReportCardPreview from "../../components/shared/useReportCardPreview";
import { useToast } from "../../hooks/useToast";
import { academicService } from "../../services/academicService";
import { classService } from "../../services/academicsService";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";
import { reportCommentService } from "../../services/reportCommentService";
import { formatNormalizedScore } from "../../utils/scoreDisplay.js";
import { activeCommentTemplatesForScore } from "../../utils/scoreRanges.js";
import {
  RecordList,
  SelectControl,
  WorkspacePanel,
} from "./AcademicWorkspacePrimitives";

const CARD_PAGE_SIZE = 100;
const READINESS_PAGE_SIZE = 50;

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

const termLabel = (item) =>
  String(item?.display_name || item?.name || "No term").replaceAll("_", " ");

const humanize = (value, fallback = "Not set") =>
  String(value || fallback)
    .replaceAll("_", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());

const asNumber = (value) => {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
};

const formatPerformanceScore = (value) =>
  formatNormalizedScore(asNumber(value)?.toFixed(2), "–");

const commentOptionLabel = (template) => {
  const text = String(template?.text || "").trim();
  if (!text) return "Saved comment";
  return text.length > 90 ? `${text.slice(0, 87)}...` : text;
};

const templatesForPerformance = (templates, performance) =>
  activeCommentTemplatesForScore(templates, performance)
    .sort((left, right) => Number(Boolean(right.is_default)) - Number(Boolean(left.is_default)));

const templateOptions = (matches) =>
  matches.map((item) => ({
    value: item.id,
    label: commentOptionLabel(item),
    description: `${item.minimum_score}–${item.maximum_score}%${
      item.is_default ? " · Default" : ""
    }`,
  }));

const statusVariant = (value) => {
  const status = String(value || "").toLowerCase();
  if (
    [
      "complete",
      "ready",
      "published",
      "submitted",
      "submitted_or_overridden",
      "available",
    ].includes(status)
  ) {
    return "success";
  }
  if (
    [
      "missing",
      "needs_review",
      "override_required",
      "outdated",
      "incomplete",
    ].includes(status)
  ) {
    return "error";
  }
  if (["draft", "manual", "waiting_for_results"].includes(status)) {
    return "warning";
  }
  return "default";
};

function StatusBadge({ value }) {
  return <Badge variant={statusVariant(value)}>{humanize(value)}</Badge>;
}

function commentHint(draft, matches, disabled, editing) {
  if (disabled) return "No score available for matching comments.";
  if (draft.mode === "template") {
    if (draft.templateId) return "The previous template is unavailable. Choose another comment or review the existing text in Manual.";
    return matches.length ? "Choose a saved comment to preview it." : "No matching saved comments. Choose Manual to write one.";
  }
  if (matches.length) return "This range needs exactly one default. Choose Saved comments or Manual.";
  return editing
    ? "No default matches this score. Choose Manual to write a comment."
    : "No default matches this score. The draft will have no principal comment unless you choose Manual.";
}

function PrincipalCommentFields({ draft, matches, onChange, disabled, busy, editing = false }) {
  const selected = selectedCommentTemplate(draft, matches);
  const sources = [
    ["default", "Default", "Use my performance-range default"],
    ["template", "Saved comments", "Choose a matching saved comment"],
    ["manual", "Manual", "Write a manual comment"],
  ];
  return (
    <fieldset className="min-w-0 space-y-3" disabled={busy}>
      <legend className="text-sm font-semibold text-text-soft">Comment source</legend>
      <div className="grid grid-cols-[1fr_1.5fr_1fr] rounded-xl border border-border bg-surface p-1">
        {sources.map(([mode, label, title]) => (
          <label key={mode} title={title} className="relative flex min-w-0">
            <input
              type="radio"
              name="principal-comment-source"
              className="peer sr-only"
              checked={draft.mode === mode}
              onChange={() => onChange({ mode })}
            />
            <span className="flex min-h-11 w-full cursor-pointer items-center justify-center rounded-lg px-1 text-center text-sm font-medium text-text-soft peer-checked:bg-primary peer-checked:text-primary-foreground peer-focus-visible:ring-2 peer-focus-visible:ring-primary peer-focus-visible:ring-offset-2">
              {label}
            </span>
          </label>
        ))}
      </div>
      {draft.mode === "manual" ? (
        <>
          <label className="grid gap-1.5 text-sm font-medium text-text-soft">
            Principal comment
            <textarea
              className="min-h-28 w-full rounded-xl border border-border bg-surface px-3 py-2 text-base font-normal text-text outline-none focus:border-primary focus:ring-2 focus:ring-primary/15 sm:text-sm"
              rows={5}
              maxLength={2000}
              value={draft.comment}
              onChange={(event) => onChange({ comment: event.target.value })}
            />
          </label>
          <p className="text-sm text-text-muted">
            You can switch options without losing this text until you close the form or change students.
          </p>
        </>
      ) : (
        <>
          {draft.mode === "template" && matches.length > 0 ? (
            <SelectControl
              label="Matching saved comment"
              value={selected?.id || ""}
              onChange={(templateId) => onChange({ templateId })}
              options={templateOptions(matches)}
              disabled={disabled || busy}
            />
          ) : null}
          <div role="status" className="rounded-xl bg-surface-muted/70 p-3 text-sm text-text-soft">
            {selected ? (
              <>
                <p className="font-semibold">
                  {selected.is_default ? "Default comment" : "Saved comment"} · {Number(selected.minimum_score)}–{Number(selected.maximum_score)}%
                </p>
                <p className="mt-1 whitespace-pre-wrap break-words text-text">{selected.text}</p>
              </>
            ) : commentHint(draft, matches, disabled, editing)}
          </div>
        </>
      )}
    </fieldset>
  );
}

function ReportCardsWorkspace({ activeTab, onContextChange }) {
  const { showSuccess, showError, showWarning } = useToast();
  const [searchParams, setSearchParams] = useSearchParams();
  const { saved, remember } = useWorkspaceFilters("admin-report-cards");
  const scopeFields = ["class_id", "academic_session_id", "academic_term_id"];
  const [initialFilters] = useState(() => readFilterScope(
    searchParams, activeTab === "overview" ? saved : {}, scopeFields,
  ));
  const baselineLoaded = useRef(false);
  const [sessions, setSessions] = useState([]);
  const [terms, setTerms] = useState([]);
  const [classes, setClasses] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [overview, setOverview] = useState(null);
  const [cards, setCards] = useState([]);
  const [cardTotal, setCardTotal] = useState(0);
  const [cardPage, setCardPage] = useState(0);
  const [cardSearch, setCardSearch] = useState(initialFilters.search || "");
  const [appliedCardSearch, setAppliedCardSearch] = useState((initialFilters.search || "").trim());
  const cardRequestVersion = useRef(0);
  const overviewRequestVersion = useRef(0);

  useEffect(() => {
    const timer = window.setTimeout(() => setAppliedCardSearch(cardSearch.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [cardSearch]);
  const [filters, setFilters] = useState({
    class_id: "",
    academic_session_id: "",
    academic_term_id: "",
    status: ["draft", "published", "archived"].includes(initialFilters.status) ? initialFilters.status : "",
    record_state: ["current", "outdated", "superseded"].includes(initialFilters.record_state) ? initialFilters.record_state : "",
  });
  const [selectedStudent, setSelectedStudent] = useState(null);
  const [generationDraft, setGenerationDraft] = useState(commentDraft);
  const [generationError, setGenerationError] = useState("");
  const preview = useReportCardPreview("admin", { enabled: activeTab === "overview" });
  const previewCard = preview.card;
  const [principalEditor, setPrincipalEditor] = useState(null);
  const [revisionTarget, setRevisionTarget] = useState(null);
  const [rankReview, setRankReview] = useState(null);
  const [saving, setSaving] = useState("");
  const [loading, setLoading] = useState(true);
  const [overviewLoading, setOverviewLoading] = useState(false);
  const [error, setError] = useState("");
  const [settledCardsKey, setSettledCardsKey] = useState("");
  const settledCardsRef = useRef("");
  const [cardsListError, setCardsListError] = useState("");
  const cardsKey = filters.class_id && filters.academic_session_id && filters.academic_term_id
    ? JSON.stringify([filters, cardPage, appliedCardSearch])
    : "";
  const cardsUpdating = Boolean(cardsKey && settledCardsKey !== cardsKey);
  useDashboardStartupPending(
    preview.cardId ? preview.loading : loading || Boolean(!error && activeTab === "overview" && cardsKey && settledCardsKey !== cardsKey),
    "Loading report cards...",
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

  const loadBase = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [{ sessions: nextSessions, terms: nextTerms }, classResponse, templateResponse] =
        await Promise.all([
          loadAcademicResultPeriods(academicService),
          classService.getClasses({ limit: 100, activeOnly: false }),
          reportCommentService.listAdminTemplates({ include_archived: false }),
        ]);
      const nextClasses = asItems(classResponse);
      const { session: currentSession, term: currentTerm } =
        resolveAcademicResultPeriod(nextSessions, nextTerms);

      setSessions(nextSessions);
      setTerms(nextTerms);
      setClasses(nextClasses);
      setTemplates(asItems(templateResponse).filter((item) => item.status === "active"));
      const restoreInitialFilters = !baselineLoaded.current;
      baselineLoaded.current = true;
      setFilters((current) => {
        const requested = restoreInitialFilters ? initialFilters : current;
        const { session, term } = resolveAcademicResultPeriod(nextSessions, nextTerms, requested);
        const classId = nextClasses.some((item) => item.id === requested.class_id) ? requested.class_id : nextClasses[0]?.id || "";
        return {
          ...current,
          class_id: classId,
          academic_session_id: session?.id || "",
          academic_term_id: term?.id || "",
        };
      });
      onContextChange?.({ currentSession, currentTerm });
    } catch (requestError) {
      const message = getErrorMessage(requestError, "Could not load report-card setup.");
      setError(message);
      showError(message);
    } finally {
      setLoading(false);
    }
  }, [initialFilters, onContextChange, showError]);

  const fetchOverview = useCallback(async ({ quiet = false, signal } = {}) => {
    const version = ++overviewRequestVersion.current;
    if (!filters.class_id || !filters.academic_session_id || !filters.academic_term_id) {
      setOverview(null);
      setOverviewLoading(false);
      return;
    }
    if (!quiet) setOverviewLoading(true);
    try {
      const response = await reportCardService.getClassOverview({
        class_id: filters.class_id,
        academic_session_id: filters.academic_session_id,
        academic_term_id: filters.academic_term_id,
        limit: READINESS_PAGE_SIZE,
      }, { signal });
      if (!signal?.aborted && version === overviewRequestVersion.current) setOverview(response);
    } catch (requestError) {
      if (signal?.aborted || version !== overviewRequestVersion.current || quiet) return;
      setOverview(null);
      showError(getErrorMessage(requestError, "Could not load report readiness."));
    } finally {
      if (!signal?.aborted && version === overviewRequestVersion.current) setOverviewLoading(false);
    }
  }, [
    filters.academic_session_id,
    filters.academic_term_id,
    filters.class_id,
    showError,
  ]);

  const overviewKey = JSON.stringify([activeTab, filters.class_id, filters.academic_session_id, filters.academic_term_id]);
  const loadOverview = useAcademicRequestQueue(overviewKey, fetchOverview);

  const fetchCards = useCallback(async ({ quiet = false, signal } = {}) => {
    const backgroundRefresh = quiet && settledCardsRef.current === cardsKey;
    if (!backgroundRefresh) setCardsListError("");
    const requestVersion = ++cardRequestVersion.current;
    if (!filters.class_id || !filters.academic_session_id || !filters.academic_term_id) {
      setCards([]);
      setCardTotal(0);
      return;
    }
    try {
      const response = await reportCardService.listAdminReportCards({
        class_id: filters.class_id,
        academic_session_id: filters.academic_session_id,
        academic_term_id: filters.academic_term_id,
        status: filters.status || undefined,
        record_state: filters.record_state || undefined,
        search: appliedCardSearch || undefined,
        skip: cardPage * CARD_PAGE_SIZE,
        limit: CARD_PAGE_SIZE,
      }, { signal });
      if (signal?.aborted || requestVersion !== cardRequestVersion.current) return;
      setCards(asItems(response));
      setCardTotal(Number(response?.total || 0));
    } catch (requestError) {
      if (signal?.aborted || requestVersion !== cardRequestVersion.current || backgroundRefresh) return;
      setCards([]);
      setCardTotal(0);
      setCardsListError(getErrorMessage(requestError, "Could not load report cards."));
    } finally {
      if (!signal?.aborted && requestVersion === cardRequestVersion.current) {
        settledCardsRef.current = cardsKey;
        setSettledCardsKey(cardsKey);
      }
    }
  }, [cardPage, cardsKey, filters, appliedCardSearch]);
  const loadCards = useAcademicRequestQueue(cardsKey, fetchCards);

  const principalCardId = principalEditor?.card.id;
  const principalRefresh = useRef(null);
  useEffect(() => () => principalRefresh.current?.abort(), [principalCardId]);
  const loadPrincipal = useAcademicRequestQueue(principalCardId, async ({ controller }) => {
    if (!principalCardId || saving) return;
    principalRefresh.current = controller;
    await reportCardService.getAdminReportCard(principalCardId, { signal: controller.signal }).then((card) => {
      if (controller.signal.aborted) return;
      setPrincipalEditor((current) => {
        if (current?.card.id !== principalCardId) return current;
        const prior = current.card;
        const original = commentDraft(prior);
        const dirty = current.comment !== original.comment || current.templateId !== original.templateId ||
          current.mode !== original.mode;
        const changed = prior.principal_comment !== card.principal_comment ||
          prior.principal_comment_source_template_id !== card.principal_comment_source_template_id ||
          prior.average_score !== card.average_score;
        return {
          ...current, card,
          conflict: current.conflict || Boolean(card.superseded_at) || card.status !== "draft" || (dirty && changed),
          ...(dirty ? {} : commentDraft(card)),
        };
      });
    }).catch(() => {});
  });
  useAcademicRealtime({
    enabled: Boolean(principalCardId && !saving),
    domains: ["report_cards"],
    classId: principalEditor?.card.class_id,
    termId: principalEditor?.card.academic_term_id,
    studentId: principalEditor?.card.student_id,
  }, () => void loadPrincipal({ quiet: true }));

  useAcademicRealtime({
    enabled: Boolean(filters.class_id && filters.academic_term_id && ["overview", "generate"].includes(activeTab)),
    domains: ["report_cards", "broadsheet"],
    classId: filters.class_id,
    termId: filters.academic_term_id,
  }, () => {
    if (activeTab === "overview" && !preview.cardId) void loadCards({ quiet: true });
    void loadOverview({ quiet: true });
  });

  useEffect(() => {
    loadBase();
  }, [loadBase]);

  useEffect(() => {
    loadCards();
    return () => { cardRequestVersion.current += 1; };
  }, [loadCards]);

  useEffect(() => {
    if (["overview", "generate"].includes(activeTab)) loadOverview();
    return () => { overviewRequestVersion.current += 1; };
  }, [activeTab, loadOverview]);

  useEffect(() => {
    setGenerationError("");
    if (activeTab !== "generate") {
      setSelectedStudent(null);
      setGenerationDraft(commentDraft());
    }
  }, [activeTab]);

  const sessionOptions = useMemo(
    () => sessions.map((item) => ({ value: item.id, label: item.name })),
    [sessions],
  );
  const termOptions = useMemo(
    () =>
      termsForSession(terms, filters.academic_session_id)
        .map((item) => ({ value: item.id, label: termLabel(item) })),
    [filters.academic_session_id, terms],
  );
  const classOptions = useMemo(
    () => classes.map((item) => ({ value: item.id, label: classLabel(item) })),
    [classes],
  );

  const rows = overview?.items || [];
  const readinessTotal = Number(overview?.total || 0);
  const generationMatches = useMemo(
    () => templatesForPerformance(templates, selectedStudent?.performance_percentage),
    [selectedStudent?.performance_percentage, templates],
  );
  const editorMatches = useMemo(
    () => templatesForPerformance(templates, principalEditor?.card?.average_score),
    [principalEditor?.card?.average_score, templates],
  );

  const updateFilters = (patch) => {
    if (activeTab === "overview") {
      remember({ ...filters, search: cardSearch, ...patch });
      replaceFilterScope(searchParams, setSearchParams, scopeFields, patch);
    }
    cardRequestVersion.current++;
    if ("class_id" in patch || "academic_session_id" in patch || "academic_term_id" in patch) {
      overviewRequestVersion.current++;
      setOverview(null);
    }
    setCardPage(0);
    resetSingleCreate();
    setFilters((current) => ({ ...current, ...patch }));
  };

  const buildGenerationPayload = () => {
    const payload = {
      academic_session_id: filters.academic_session_id,
      academic_term_id: filters.academic_term_id,
      student_id: selectedStudent.student_id,
    };
    if (generationDraft.mode === "default") {
      payload.apply_default_principal_template = true;
    } else if (generationDraft.mode === "template") {
      payload.principal_template_id = generationDraft.templateId;
    } else {
      payload.principal_comment = generationDraft.comment.trim();
    }
    return payload;
  };

  const resetSingleCreate = () => {
    setSelectedStudent(null);
    setGenerationDraft(commentDraft());
    setGenerationError("");
  };

  const generate = async ({ addMore = false } = {}) => {
    if (saving === "generate") return;
    if (!selectedStudent) {
      showWarning("Select a student first.");
      return;
    }
    if (selectedStudent?.report_readiness !== "ready") {
      showWarning("Resolve result or teacher-comment blockers before generating this report.");
      return;
    }
    if (generationDraft.mode === "template" && !selectedCommentTemplate(generationDraft, generationMatches)) {
      showWarning("Choose a principal comment for this performance range.");
      return;
    }
    if (generationDraft.mode === "manual" && !generationDraft.comment.trim()) {
      showWarning("Enter the principal comment to use.");
      return;
    }

    setSaving("generate");
    setGenerationError("");
    try {
      const payload = buildGenerationPayload();
      await reportCardService.generateReportCard(payload);
      showSuccess("Report card generated as a draft.");
      await Promise.all([loadCards(), loadOverview()]);
      if (addMore) resetSingleCreate();
      else selectView("overview");
    } catch (requestError) {
      setGenerationError(getErrorMessage(requestError, "Could not generate report card."));
    } finally {
      setSaving("");
    }
  };

  const refreshLifecycleConflict = async (requestError) => {
    if (![404, 409].includes(requestError?.response?.status ?? requestError?.status)) return false;
    setRevisionTarget(null);
    await Promise.all([loadCards(), loadOverview(), preview.cardId ? preview.refresh() : null]);
    return true;
  };

  const publish = async (card, confirmation) => {
    if (!canActOnReport(card, "publish")) return;
    setSaving(card.id);
    try {
      await reportCardService.publishReportCard(card.id, confirmation);
      setRankReview(null);
      showSuccess("Report card published as the current official version.");
      if (preview.cardId === card.id) preview.close();
      await Promise.all([loadCards(), loadOverview()]);
    } catch (requestError) {
      const impact = requestError?.response?.data;
      if (requestError?.response?.status === 409 &&
          impact?.conflict_code === "report_rank_confirmation" && impact.rank_confirmation) {
        setRankReview({ card, impact, changed: Boolean(confirmation) });
        return;
      }
      setRankReview(null);
      showError(getErrorMessage(requestError, "Could not publish report card."));
      await refreshLifecycleConflict(requestError);
    } finally {
      setSaving("");
    }
  };

  const regenerate = async (card) => {
    if (!canActOnReport(card, "revise")) return;
    setSaving(card.id);
    try {
      const replacement = await reportCardService.regenerateReportCard(card.id);
      showSuccess(
        card.status === "published"
          ? `Editable revision v${replacement?.version || Number(card.version || 1) + 1} created. The published version remains available until this draft is published.`
          : `Replacement report draft v${replacement?.version || Number(card.version || 1) + 1} created.`,
      );
      setRevisionTarget(null);
      if (preview.cardId === card.id) preview.close();
      await Promise.all([loadCards(), loadOverview()]);
    } catch (requestError) {
      showError(getErrorMessage(requestError, "Could not create the replacement report draft."));
      await refreshLifecycleConflict(requestError);
    } finally {
      setSaving("");
    }
  };

  const cardPeriodKey = (card) =>
    [card.student_id, card.academic_session_id, card.academic_term_id].join(":");
  const periodsWithDraft = new Set(
    cards
      .filter(
        (card) =>
          card.status === "draft" && !card.superseded_at,
      )
      .map(cardPeriodKey),
  );

  // Both the list and the preview may have refreshed while a confirmation
  // dialog was open. Supersession is irreversible, so any known historical
  // snapshot must win over an older actionable snapshot of the same ID.
  const reportActionFlags = (card) => ({
    outdated: card.is_outdated,
    superseded: Boolean(card.superseded_at),
    hasRevisionDraft: periodsWithDraft.has(cardPeriodKey(card)),
    busy: saving === card.id,
  });
  const canActOnReport = (card, action) => {
    if (!card || saving) return false;
    const snapshots = [card, cards.find((item) => item.id === card.id), previewCard?.id === card.id ? previewCard : null].filter(Boolean);
    return snapshots.every((snapshot) =>
      reportCardActionOptions(snapshot.status, reportActionFlags(snapshot)).some((option) => option.key === action && !option.disabled));
  };

  const openPrincipalEditor = (card) => {
    if (!canActOnReport(card, "editComment")) return;
    setPrincipalEditor({ card, ...commentDraft(card) });
  };

  const savePrincipalComment = async (event) => {
    event.preventDefault();
    if (!principalEditor || principalEditor.conflict || !canActOnReport(principalEditor.card, "editComment")) return;
    const payload = draftCommentUpdate(principalEditor, editorMatches);
    if (!payload) {
      showWarning("Choose a matching saved comment or enter a principal comment.");
      return;
    }
    principalRefresh.current?.abort();
    setSaving("principal");
    try {
      const updated = await reportCardService.updatePrincipalComment(principalEditor.card.id, payload);
      showSuccess("Principal comment updated on this draft.");
      setPrincipalEditor(null);
      preview.updateCard(updated);
      await loadCards();
    } catch (requestError) {
      showError(getErrorMessage(requestError, "Could not update the principal comment."));
      if (await refreshLifecycleConflict(requestError)) {
        setPrincipalEditor((current) => current ? { ...current, conflict: true } : null);
      }
    } finally {
      setSaving("");
    }
  };

  const rowActions = (card) => (
    <ReportCardActionMenu
      studentLabel={card.student_name || card.admission_number || "student"}
      status={card.status}
      {...reportActionFlags(card)}
      onPreview={() => preview.open(card.id)}
      onEditComment={() => openPrincipalEditor(card)}
      onPublish={() => publish(card)}
      onRevise={() => { if (canActOnReport(card, "revise")) setRevisionTarget(card); }}
    />
  );

  const previewActions = (card) => (
    <>
      {reportCardActionOptions(card.status, reportActionFlags(card)).filter((option) => option.key !== "preview").map(({ key, label }) => (
        <Button key={key} type="button" variant={key === "publish" ? "success" : "outline"}
          disabled={!canActOnReport(card, key)}
          onClick={() => {
            if (!canActOnReport(card, key)) return;
            if (key === "editComment") openPrincipalEditor(card);
            if (key === "publish") void publish(card);
            if (key === "revise") setRevisionTarget(card);
          }}>
          {key === "publish" ? <><CheckCircle2 className="h-4 w-4" /> Publish official version</> : key === "editComment" ? "Edit principal comment" : label}
        </Button>
      ))}
    </>
  );

  const contextSelectors = (
    <div className="grid gap-3 rounded-xl border border-border/70 bg-surface px-4 py-4 sm:grid-cols-3">
      <SelectControl
        label="Class"
        value={filters.class_id}
        onChange={(value) => updateFilters({ class_id: value })}
        options={classOptions}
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
        required
      />
      <SelectControl
        label="Academic term"
        value={filters.academic_term_id}
        onChange={(value) => updateFilters({ academic_term_id: value })}
        options={termOptions}
        required
      />
    </div>
  );

  const broadsheetQuery = new URLSearchParams({
    class_id: filters.class_id, academic_session_id: filters.academic_session_id,
    academic_term_id: filters.academic_term_id,
  });
  const pageReadyCount = rows.filter((row) => row.report_readiness === "ready").length;
  const contextSummary = (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-surface px-4 py-3 text-sm">
      <span className="text-text-muted">
        {overview && !overviewLoading
          ? `${rows.length < readinessTotal ? "Readiness preview: " : ""}${pageReadyCount} ready · ${rows.length - pageReadyCount} need attention${rows.length < readinessTotal ? ` (first ${rows.length} of ${readinessTotal})` : ""}`
          : "Check locked results and teacher comments in Broadsheet."}
      </span>
      <Link className="inline-flex min-h-10 items-center font-semibold text-primary hover:underline"
        to={`/admin/academic/results/broadsheet?${broadsheetQuery}`}>Review in Broadsheet</Link>
    </div>
  );

  if (!preview.cardId && error && !loading) {
    return (
      <WorkspacePanel title="Report cards unavailable">
        <p className="text-sm text-error">{error}</p>
        <Button type="button" className="mt-4" onClick={loadBase}>Retry</Button>
      </WorkspacePanel>
    );
  }

  if (activeTab === "generate") {
    return (
      <div className="space-y-4">
        {contextSelectors}
        {contextSummary}
        <WorkspacePanel
          title="Create report card"
          description="Find one student in the selected class and term. For a whole class, use Bulk Operations."
          actions={
            <Button type="button" variant="outline" onClick={() => selectView("overview")}>
              <ArrowLeft className="h-4 w-4" /> Back to reports
            </Button>
          }
        >
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(300px,0.85fr)]">
            <div className="space-y-4">
              <ReportCardStudentSearch
                key={`${filters.class_id}:${filters.academic_session_id}:${filters.academic_term_id}`}
                classId={filters.class_id}
                sessionId={filters.academic_session_id}
                termId={filters.academic_term_id}
                student={selectedStudent}
                disabled={saving === "generate"}
                onSelect={(student) => {
                  setSelectedStudent(student);
                  setGenerationDraft(commentDraft());
                  setGenerationError("");
                }}
              />
              {selectedStudent && selectedStudent.report_readiness !== "ready" ? (
                <p className="text-sm text-text-muted">Resolve result or teacher-comment blockers in Broadsheet before generating this report.</p>
              ) : null}
            </div>
            <div className="min-w-0 space-y-3 rounded-xl border border-border/70 bg-surface p-4">
              <p className="font-semibold text-text">Principal comment</p>
              {selectedStudent ? (
                <>
                  <div className="rounded-lg bg-surface-muted/70 px-3 py-2 text-sm text-text-soft">
                    Overall performance: <span className="font-semibold text-text">{formatPerformanceScore(selectedStudent.performance_percentage)}</span>
                  </div>
                  <PrincipalCommentFields
                    draft={generationDraft}
                    matches={generationMatches}
                    onChange={(patch) => setGenerationDraft((current) => ({ ...current, ...patch }))}
                    disabled={asNumber(selectedStudent?.performance_percentage) === null}
                    busy={saving === "generate"}
                  />
                </>
              ) : (
                <p className="text-sm text-text-muted">Select a student to preview the default comment or write your own.</p>
              )}
            </div>
          </div>
          {generationError ? (
            <p role="alert" className="mt-3 rounded-xl border border-error/30 bg-error/10 px-3 py-2 text-sm text-error">{generationError}</p>
          ) : null}
          <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:justify-end">
            <Button type="button" onClick={() => generate({ addMore: false })}
              disabled={saving === "generate" || selectedStudent?.report_readiness !== "ready"}>
              <FilePlus2 className="h-4 w-4" />
              {saving === "generate" ? "Creating..." : "Create & Exit"}
            </Button>
            <Button type="button" variant="outline" onClick={() => generate({ addMore: true })}
              disabled={saving === "generate" || selectedStudent?.report_readiness !== "ready"}>
              Create & Add More
            </Button>
          </div>
        </WorkspacePanel>
      </div>
    );
  }

  return (
    <>
      {preview.cardId ? (
        <ReportCardPreview role="admin" card={previewCard} loading={preview.loading}
          error={preview.error} onBack={preview.close}
          actions={previewCard ? previewActions(previewCard) : null} />
      ) : (
        <>
          <div className="mb-4 grid gap-3 rounded-xl border border-border/70 bg-surface px-4 py-4 sm:grid-cols-2 xl:grid-cols-5">
            <SelectControl label="Class" value={filters.class_id} onChange={(value) => updateFilters({ class_id: value })} options={classOptions} required />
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
            <SelectControl
              label="Lifecycle"
              value={filters.status}
              onChange={(value) => updateFilters({ status: value })}
              options={[
                { value: "draft", label: "Draft" },
                { value: "published", label: "Published" },
                { value: "archived", label: "Archived" },
              ]}
              placeholder="All lifecycle states"
              clearable
            />
            <SelectControl
              label="Record state"
              value={filters.record_state}
              onChange={(value) => updateFilters({ record_state: value })}
              options={[
                { value: "current", label: "Current" },
                { value: "outdated", label: "Outdated" },
                { value: "superseded", label: "Superseded" },
              ]}
              placeholder="All record states"
              clearable
            />
          </div>

          <div className="mb-4">{contextSummary}</div>
          <RecordList
            title={`Report cards${loading || cardsUpdating ? "" : ` (${cardTotal})`}`}
            description="Drafts can be edited, regenerated and published. Published reports stay immutable; create an editable revision when corrections are required."
            actions={
              <Button type="button" onClick={() => selectView("generate")}>
                <FilePlus2 className="h-4 w-4" /> Create report
              </Button>
            }
            items={cards}
            searchValue={cardSearch}
            onSearchChange={(value) => { setCardPage(0); setCardSearch(value); remember({ ...filters, search: value }); }}
            loading={loading}
            updating={cardsUpdating}
            updateLabel="Updating report cards…"
            error={cardsUpdating ? "" : cardsListError}
            onRetry={() => {
              settledCardsRef.current = "";
              setSettledCardsKey("");
              void loadCards();
            }}
            emptyIcon={FileText}
            emptyTitle="No report cards found"
            emptyDescription="No generated report cards match the selected class, period and lifecycle filters."
            recordLabel="Student report"
            detailsLabel="Outcome"
            renderTitle={(card) => card.student_name || card.admission_number || "Student"}
            renderMeta={(card) => `${card.admission_number || "No admission number"} · Version ${card.version || 1}`}
            renderDescription={(card) =>
              `Performance ${formatPerformanceScore(card.average_score)} · Position ${
                card.position ? `${card.position}/${card.position_out_of || "–"}` : "–"
              }${card.department_name ? ` · ${card.department_name}` : ""}${
                card.status === "draft" && !card.principal_comment ? " · No principal comment" : ""
              }`
            }
            renderStatus={reportCardDisplayStatus}
            renderActions={rowActions}
            renderInspector={(card, updating) => <ReportInspector card={card} actions={updating ? null : rowActions(card)} />}
          />

          <div className="mt-4">
            <Pager page={cardPage} total={cardTotal} pageSize={CARD_PAGE_SIZE} onPage={setCardPage} disabled={cardsUpdating || Boolean(cardsListError)} />
          </div>



        </>
      )}

      <Modal
        open={Boolean(principalEditor)}
        title="Edit principal comment"
        description="Use a saved comment for this score or write your own."
        onClose={() => setPrincipalEditor(null)}
      >
        {principalEditor ? (
          <form className="space-y-4" onSubmit={savePrincipalComment}>
            <div className="flex flex-wrap justify-between gap-2 rounded-lg bg-surface-muted/70 px-3 py-2 text-sm font-semibold text-text">
              <span className="min-w-0 break-words">{principalEditor.card.student_name || principalEditor.card.admission_number || "Report performance"}</span>
              <span>{formatPerformanceScore(principalEditor.card.average_score)}</span>
            </div>
            <PrincipalCommentFields
              draft={principalEditor}
              matches={editorMatches}
              onChange={(patch) => setPrincipalEditor((current) => ({ ...current, ...patch }))}
              disabled={asNumber(principalEditor.card.average_score) === null}
              busy={saving === "principal"}
              editing
            />
            {principalEditor.conflict ? <p role="status" className="rounded-xl border border-warning/30 bg-warning-soft p-3 text-sm text-text">
              This report or comment changed while you were editing. Your draft is kept here. Copy any wording you want to keep, then reopen the latest report before saving.
            </p> : null}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setPrincipalEditor(null)}>Cancel</Button>
              <Button
                type="submit"
                disabled={principalEditor.conflict || !draftCommentUpdate(principalEditor, editorMatches) ||
                  !canActOnReport(principalEditor.card, "editComment")}
              >
                {saving === "principal" ? "Saving..." : "Save principal comment"}
              </Button>
            </div>
          </form>
        ) : null}
      </Modal>

      <Modal
        open={Boolean(rankReview)}
        title={rankReview?.impact.is_revision ? "Publish this revision?" : "Update class positions?"}
        description="Review the class positions before publishing."
        onClose={() => { if (!saving) setRankReview(null); }}
        closeOnOverlay={!saving}
        showClose={!saving}
        footer={rankReview ? (
          <div className="flex flex-wrap justify-end gap-2">
            <Button type="button" variant="outline" disabled={Boolean(saving)} onClick={() => setRankReview(null)}>
              Cancel
            </Button>
            <Button type="button" variant="success"
              disabled={!canActOnReport(rankReview.card, "publish")}
              onClick={() => publish(rankReview.card, rankReview.impact.rank_confirmation)}>
              {saving ? "Publishing…" : rankReview.impact.affected_count ? "Publish and update positions" : "Publish revision"}
            </Button>
          </div>
        ) : null}
      >
        {rankReview ? (
          <div className="space-y-3 text-sm" aria-live="polite">
            {rankReview.changed ? <p role="alert" className="text-warning">The report or rankings changed. Review the new details before confirming.</p> : null}
            <p className="font-semibold">
              {rankReview.card.student_name || rankReview.card.admission_number || "Student"}
              {" · Position "}{rankReview.impact.position} of {rankReview.impact.position_out_of}
            </p>
            <p>
              {rankReview.impact.affected_count
                ? `Weave will reissue ${rankReview.impact.affected_count} other report ${rankReview.impact.affected_count === 1 ? "card" : "cards"} with updated positions. Classmates’ marks and comments will stay the same.`
                : "No other published report cards will change."}
            </p>
            <p className="text-text-muted">No position alerts will be sent.</p>
          </div>
        ) : null}
      </Modal>

      <Modal
        open={Boolean(revisionTarget)}
        title={
          revisionTarget?.status === "published"
            ? "Create an editable report revision?"
            : "Regenerate this report draft?"
        }
        description={
          revisionTarget?.status === "published"
            ? "Weave will preserve the published report as the official version and create a new draft from the latest locked results and comments. Families will not see the revision until you publish it."
            : "Weave will archive this draft and create a replacement from the latest locked results and comments."
        }
        onClose={() => (saving ? undefined : setRevisionTarget(null))}
        footer={
          revisionTarget ? (
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" disabled={saving === revisionTarget.id} onClick={() => setRevisionTarget(null)}>
                Cancel
              </Button>
              <Button type="button" disabled={!canActOnReport(revisionTarget, "revise")} onClick={() => regenerate(revisionTarget)}>
                {saving === revisionTarget.id
                  ? "Creating..."
                  : revisionTarget.status === "published"
                    ? "Create revision draft"
                    : "Regenerate draft"}
              </Button>
            </div>
          ) : null
        }
      >
        {revisionTarget ? (
          <div className="rounded-xl border border-border/70 bg-surface-muted/30 px-4 py-3 text-sm text-text-muted">
            <span className="font-semibold text-text">
              {revisionTarget.student_name || revisionTarget.admission_number || "Student"}
            </span>{" "}
            · Version {revisionTarget.version || 1} · {humanize(reportCardDisplayStatus(revisionTarget))}
            {!saving && !canActOnReport(revisionTarget, "revise") ? (
              <p role="status" className="mt-2 text-warning">This report is no longer eligible for revision. Close this dialog and open the latest report.</p>
            ) : null}
          </div>
        ) : null}
      </Modal>
    </>
  );
}

function Pager({ page, total, pageSize, onPage, disabled = false }) {
  const first = total === 0 ? 0 : page * pageSize + 1;
  const last = Math.min(total, (page + 1) * pageSize);
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-text-muted">
      <span>{!disabled ? `Showing ${first}–${last} of ${total}` : ""}</span>
      <div className="flex gap-2">
        <Button type="button" size="small" variant="outline" disabled={disabled || page <= 0} onClick={() => onPage(Math.max(0, page - 1))}>Previous</Button>
        <Button type="button" size="small" variant="outline" disabled={disabled || (page + 1) * pageSize >= total} onClick={() => onPage(page + 1)}>Next</Button>
      </div>
    </div>
  );
}

function ReportInspector({ card, actions }) {
  return (
    <div className="overflow-hidden rounded-xl border border-border/70 bg-surface">
      <div className="border-b border-border/70 p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="font-semibold text-text">{card.student_name || card.admission_number || "Student"}</p>
            <p className="mt-1 text-xs text-text-muted">Version {card.version || 1}</p>
          </div>
          <StatusBadge value={reportCardDisplayStatus(card)} />
        </div>
      </div>
      <div className="divide-y divide-border/70">
        <section className="p-4">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-text-faint">Outcome</p>
          <dl className="mt-3 space-y-2 text-sm">
            <div className="flex justify-between gap-4"><dt className="text-text-muted">Performance</dt><dd className="font-semibold text-text">{formatPerformanceScore(card.average_score)}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-text-muted">Position</dt><dd className="font-semibold text-text">{card.position ? `${card.position}/${card.position_out_of || "–"}` : "–"}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-text-muted">Department</dt><dd className="text-right font-semibold text-text">{card.department_name || "No specialization"}</dd></div>
          </dl>
        </section>
        <section className="p-4">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-text-faint">Report actions</p>
          <div className="mt-3 flex flex-wrap gap-2">{actions}</div>
        </section>
      </div>
    </div>
  );
}

export default ReportCardsWorkspace;
