import { useEffect, useState } from "react";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import { BarChart3, Bell, FileText, GraduationCap, Link2, Users } from "lucide-react";

import DashboardLayout from "../../components/layout/DashboardLayout";
import LoadingState from "../../components/shared/LoadingState";
import {
  DashboardFocusCard,
  DashboardListCard,
  DashboardMetricCard,
  DashboardQuickActions,
  DashboardWelcomePanel,
} from "../../components/dashboard/DashboardPrimitives";
import DashboardCalendarPanel from "../../features/schoolCalendar/components/DashboardCalendarPanel";
import { cn } from "../../utils/cn";
import { academicService } from "../../services/academicService";
import { authSession, getErrorMessage, isAbortError } from "../../services/api";
import { dashboardService } from "../../services/dashboard.service";
import { getCachedDashboardBundle, getDashboardSessionCacheKey } from "../../services/dashboardSessionCache";
import { reportCardService } from "../../services/reportCardService";
import {
  averageScore,
  bestAndWeakestSubject,
  cleanText,
} from "../../utils/academicDashboard";
import { averageResultMaximum, formatNormalizedScore, formatScoreWithMaximum } from "../../utils/scoreDisplay.js";
import { displayName } from "../../utils/user";
import { normalizeParentChildRecord } from "./parentPageUtils";
import useParentChildren from "./useParentChildren";

function ParentDashboardPage() {
  const user = authSession.getUser();
  const firstName = user?.first_name || user?.firstname || "Parent";
  const calendarScope = `${user?.tenant_id || "global"}:${user?.membership_id || ""}:${user?.id || user?.email || ""}`;
  const {
    children,
    selectedChildId,
    selectedChildRecord,
    setSelectedChildId,
    isLoading,
    loadError,
    setLoadError,
  } = useParentChildren();
  const [parentMetrics, setParentMetrics] = useState(null);
  const [childResults, setChildResults] = useState([]);
  const [childReportCards, setChildReportCards] = useState([]);
  const [childAcademicsLoading, setChildAcademicsLoading] = useState(false);
  const [settledAcademicsChildId, setSettledAcademicsChildId] = useState("");

  const childAverage = averageScore(childResults);
  const subjectHighlights = bestAndWeakestSubject(childResults);
  const latestReportCard = childReportCards[0] || null;
  const parentStats = parentMetrics?.stats || {};

  useEffect(() => {
    let mounted = true;
    const controller = new AbortController();

    async function loadParentMetrics() {
      try {
        const cacheKey = getDashboardSessionCacheKey("parent:dashboard:metrics");
        const data = await getCachedDashboardBundle(cacheKey, () =>
          dashboardService.getParentAnalytics({ signal: controller.signal }),
        );
        if (!mounted || controller.signal.aborted) return;
        setParentMetrics(data);
      } catch (error) {
        if (!mounted || isAbortError(error)) return;
        setParentMetrics(null);
      }
    }

    loadParentMetrics();
    const handlePullRefresh = () => loadParentMetrics();
    window.addEventListener("weave:pull-refresh", handlePullRefresh);

    return () => {
      window.removeEventListener("weave:pull-refresh", handlePullRefresh);
      mounted = false;
      controller.abort();
    };
  }, []);

  useEffect(() => {
    let mounted = true;
    const controller = new AbortController();

    async function loadChildAcademics() {
      if (!selectedChildId) {
        setChildAcademicsLoading(false);
        setChildResults([]);
        setChildReportCards([]);
        return;
      }

      setChildAcademicsLoading(true);

      try {
        const cacheKey = getDashboardSessionCacheKey(`parent:child:${selectedChildId}:academics`);
        const bundle = await getCachedDashboardBundle(cacheKey, async () => {
          const [resultResponse, reportCardResponse] = await Promise.all([
            academicService.listChildResults(selectedChildId, { signal: controller.signal }),
            reportCardService.listChildReportCards(selectedChildId, { signal: controller.signal }),
          ]);

          return {
            results: resultResponse?.items || [],
            reportCards: reportCardResponse?.items || [],
          };
        });

        if (!mounted || controller.signal.aborted) return;
        setChildResults(bundle.results);
        setChildReportCards(bundle.reportCards);
      } catch (error) {
        if (!mounted || isAbortError(error)) return;
        setChildResults([]);
        setChildReportCards([]);
        setLoadError(getErrorMessage(error, "Failed to load child academic summary."));
      } finally {
        if (mounted && !controller.signal.aborted) {
          setSettledAcademicsChildId(selectedChildId);
          setChildAcademicsLoading(false);
        }
      }
    }

    loadChildAcademics();
    const handlePullRefresh = () => loadChildAcademics();
    window.addEventListener("weave:pull-refresh", handlePullRefresh);

    return () => {
      window.removeEventListener("weave:pull-refresh", handlePullRefresh);
      mounted = false;
      controller.abort();
    };
  }, [selectedChildId, setLoadError]);

  useDashboardStartupPending(
    isLoading || Boolean(selectedChildId && settledAcademicsChildId !== selectedChildId),
    "Loading parent dashboard...",
  );

  if (isLoading || childAcademicsLoading) {
    return (
      <DashboardLayout role="parent" title={`${firstName}'s Portal`}>
        <LoadingState label="Loading parent dashboard..." startup />
      </DashboardLayout>
    );
  }

  const latestResult = childResults[0];
  const latestCard = childReportCards[0];
  const selectedChildAcademicLabel = [
    latestResult?.academic_session_name || latestCard?.academic_session_name,
    cleanText(latestResult?.academic_term_name || latestCard?.academic_term_name, ""),
  ].filter(Boolean).join(" / ") || "-";
  const selectedChild = normalizeParentChildRecord(selectedChildRecord).student;
  const selectedChildName = selectedChild ? displayName(selectedChild) : "No child selected";
  const linkedStudents = parentStats.linked_students ?? children.length;
  const primaryContacts = parentStats.primary_contacts ?? children.filter((item) => item.link?.is_primary_contact).length;
  const unreadNotices = parentStats.unread_count ?? 0;
  const hasChildResults = childResults.length > 0;
  const latestAverageValue = latestReportCard
    ? formatNormalizedScore(latestReportCard.average_score, "-")
    : hasChildResults
      ? formatScoreWithMaximum(childAverage, averageResultMaximum(childResults), "-")
      : "-";

  const attentionItems = [
    unreadNotices > 0
      ? {
          key: "unread-notices",
          title: "Unread notifications",
          description: `${unreadNotices} update${unreadNotices === 1 ? "" : "s"} waiting for you.`,
          icon: Bell,
          tone: "primary",
          to: "/parent/inbox",
          value: unreadNotices,
        }
      : null,
    !selectedChildId
      ? {
          key: "link-child",
          title: "No child selected",
          description: "Link or select a child to see academic information here.",
          icon: Link2,
          tone: "warning",
          to: "/parent/student-linking",
        }
      : null,
    selectedChildId && !latestReportCard
      ? {
          key: "no-report-card",
          title: "Report card not released yet",
          description: "Published report cards will appear once the school releases them.",
          icon: FileText,
          tone: "neutral",
          to: "/parent/report-cards",
        }
      : null,
  ].filter(Boolean);

  return (
    <DashboardLayout role="parent" title={`${firstName}'s Portal`}>
      {loadError ? (
        <div className="rounded-2xl border border-error/30 bg-error-soft px-4 py-3 text-sm font-medium text-error">
          {loadError}
        </div>
      ) : null}

      {!loadError ? (
        <>
          <DashboardWelcomePanel
            variant="blue"
            title={`Welcome, ${firstName}`}
            description="Track the selected child's school progress and updates."
            chips={[
              { label: "Viewing", value: selectedChildName, tone: selectedChildRecord ? "success" : "warning" },
            ]}
          />

          <ChildSwitcher
            linkedChildren={children}
            selectedChildId={selectedChildId}
            onSelectChild={setSelectedChildId}
            academicLabel={selectedChildAcademicLabel}
          />

          <section className="dashboard-kpi-grid dashboard-kpi-grid-four grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
            <DashboardMetricCard
              label="Linked children"
              value={linkedStudents}
              description={`${primaryContacts} primary contact${primaryContacts === 1 ? "" : "s"}`}
              icon={Users}
              tone={linkedStudents > 0 ? "primary" : "warning"}
              to="/parent/student-linking"
            />
            <DashboardMetricCard
              label="Latest average"
              value={latestAverageValue}
              description="Selected child"
              icon={BarChart3}
              tone={hasChildResults || latestReportCard ? "success" : "warning"}
              to="/parent/results"
            />
            <DashboardMetricCard
              label="Report cards"
              value={childReportCards.length}
              description={latestReportCard ? cleanText(latestReportCard.academic_term_name, "Latest term") : "Awaiting release"}
              icon={FileText}
              tone={childReportCards.length > 0 ? "success" : "warning"}
              to="/parent/report-cards"
            />
            <DashboardMetricCard
              label="Unread notifications"
              value={unreadNotices}
              description="School updates"
              icon={Bell}
              tone={unreadNotices > 0 ? "warning" : "success"}
              to="/parent/inbox"
            />
          </section>

          <section className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(320px,0.8fr)]">
            <DashboardFocusCard
              title="Your child this week"
              description="A quick view of the selected child's academics."
              icon={GraduationCap}
              tone="primary"
              primaryAction={{ to: "/parent/results", label: "View results", icon: BarChart3, disabled: !selectedChildId }}
              secondaryAction={{ to: "/parent/report-cards", label: "Report cards", icon: FileText, disabled: !selectedChildId }}
            >
              <div className="grid grid-cols-2 gap-3">
                <InfoTile label="Selected child" value={selectedChildName} />
                <InfoTile label="Latest average" value={latestAverageValue} />
                <InfoTile label="Strongest subject" value={subjectHighlights.best?.label || "Awaiting results"} />
                <InfoTile label="Needs support" value={subjectHighlights.weakest?.label || "No weak spot yet"} />
              </div>
            </DashboardFocusCard>

            <DashboardListCard
              title="Needs attention"
              description="Parent tasks or updates that need a quick look."
              items={attentionItems}
              emptyTitle="Everything looks calm"
              emptyDescription="No unread notifications, linking issues, or report-card actions need attention right now."
            />
          </section>

          <section className="grid gap-5 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <DashboardCalendarPanel role="parent" actorId={user?.id || user?.email || ""} membershipId={user?.membership_id || ""} tenantId={user?.tenant_id || calendarScope} />
            <DashboardListCard
              title="Family calendar"
              description="Parent-visible events and school day status."
              items={[]}
              emptyTitle="No parent action needed"
              emptyDescription="Published holidays, meetings, closures, and school events will appear in the calendar card."
            />
          </section>

          <DashboardQuickActions
            title="Family actions"
            description="Common parent workflows."
            actions={[
              { label: "Student linking", description: "Request or manage child access", to: "/parent/student-linking", icon: Link2, tone: "primary" },
              { label: "Family insights", description: "Links and school updates", to: "/parent/analytics", icon: BarChart3, tone: "success" },
              { label: "Report cards", description: "Open published reports", to: "/parent/report-cards", icon: FileText, tone: "warning" },
              { label: "Inbox", description: "Notifications and updates", to: "/parent/inbox", icon: Bell, tone: "accent" },
            ]}
          />
        </>
      ) : null}
    </DashboardLayout>
  );
}

function InfoTile({ label, value }) {
  return (
    <div className="rounded-2xl border border-border/70 bg-surface-muted/20 px-3 py-3 sm:px-4">
      <p className="text-xs font-semibold leading-5 text-text-soft sm:text-[11px] sm:uppercase sm:tracking-wide sm:text-text-muted">{label}</p>
      <p className="mt-1 whitespace-normal break-words text-sm font-semibold leading-5 text-text sm:truncate">{value}</p>
    </div>
  );
}

function ChildSwitcher({ linkedChildren = [], selectedChildId, onSelectChild, academicLabel }) {
  return (
    <section className="flex flex-col gap-3 rounded-2xl border border-border/60 bg-surface/70 px-3 py-3 sm:flex-row sm:items-center sm:justify-between sm:px-4">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-wide text-text-muted">Viewing child</p>
        <p className="mt-0.5 whitespace-normal break-words text-sm font-semibold leading-5 text-text sm:truncate">
          {academicLabel && academicLabel !== "-" ? academicLabel : "Select a linked child"}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-2 sm:flex sm:overflow-x-auto sm:justify-end">
        {linkedChildren.length > 0 ? (
          linkedChildren.map((entry, index) => {
            const { student, link } = normalizeParentChildRecord(entry);
            const studentId = student?.id;
            const isActive = studentId === selectedChildId;
            return (
              <button
                key={link.id || studentId || `linked-child-${index}`}
                type="button"
                onClick={() => studentId && onSelectChild(studentId)}
                disabled={!studentId}
                className={cn(
                  "min-h-11 shrink-0 whitespace-normal rounded-xl border px-3 py-2 text-left text-sm font-semibold transition sm:min-h-10 sm:text-xs",
                  isActive
                    ? "border-primary bg-primary text-primary-foreground shadow-sm"
                    : "border-border/70 bg-surface text-text-soft hover:border-primary/40 hover:text-text",
                )}
              >
                {displayName(student)}
              </button>
            );
          })
        ) : (
          <p className="rounded-xl border border-dashed border-border px-3 py-2 text-sm text-text-muted">
            No linked children yet
          </p>
        )}
      </div>
    </section>
  );
}

export default ParentDashboardPage;
