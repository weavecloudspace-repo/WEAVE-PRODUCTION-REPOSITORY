import { ArrowLeft, ListTodo, RefreshCw, Stamp } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import Badge from "../../components/ui/Badge";
import { useSubscription } from "../subscriptions/useSubscription";
import { cn } from "../../utils/cn";
import AcademicOrbitNavigator from "./AcademicOrbitNavigator";
import {
  AcademicLifecycleStepper,
  AcademicStatusBadge,
} from "./AcademicWorkspacePrimitives";
import { academicWorkflowConfig } from "./academicWorkflowConfig";

const lifecycleSteps = [
  { id: "draft", label: "Draft", helper: "Setup can still change before school work starts." },
  { id: "open", label: "Open", helper: "This period is active for normal academic work." },
  { id: "closing", label: "Closing", helper: "Final checks are being completed before closure." },
  { id: "closed", label: "Closed", helper: "This period is read-only for history and reports." },
];

const secondaryActionTabs = {
  sessions: new Set(["create"]),
  terms: new Set(["create"]),
  levels: new Set(["create"]),
  "arm-labels": new Set(["create"]),
  classes: new Set(["create"]),
  subjects: new Set(["create"]),
  assignments: new Set(["assign"]),
  results: new Set(["entry"]),
  "report-cards": new Set(["generate"]),
};

const normalizeTab = (workflow, tab) => {
  const config = academicWorkflowConfig[workflow];
  if (!config) return "";
  return config.tabs.some((item) => item.id === tab) ? tab : config.defaultTab;
};

function AcademicWorkflowShell({
  workflow,
  children,
  currentSession,
  currentTerm,
  loading = false,
  actions,
  availableWorkflows,
}) {
  const config = academicWorkflowConfig[workflow];
  const { entitlements } = useSubscription();
  const showJobs = ["results", "report-cards"].includes(workflow) && Boolean(entitlements?.features?.bulk_academic_operations);
  const [searchParams, setSearchParams] = useSearchParams();
  const activeTab = normalizeTab(
    workflow,
    searchParams.get("view") || searchParams.get("tab"),
  );
  const hiddenTabs = secondaryActionTabs[workflow] || new Set();
  const visibleTabs = config.tabs.filter((tab) => !hiddenTabs.has(tab.id));

  const selectTab = (tabId) => {
    const next = new URLSearchParams(searchParams);
    next.set("view", tabId);
    next.delete("tab");
    if (workflow === "report-cards") next.delete("preview");
    setSearchParams(next, { replace: true });
  };

  return (
    <DashboardLayout
      role="admin"
      title={config.title}
      description={config.description}
      actions={actions}
    >
      <section className="min-w-0 space-y-4">
        <div className="flex flex-col gap-3 border-b border-border/70 pb-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
            <Link
              to="/admin/academic"
              className="inline-flex min-h-9 items-center gap-2 rounded-lg pr-2 text-sm font-semibold text-primary transition hover:text-primary-hover"
            >
              <ArrowLeft className="h-4 w-4" />
              Academic Hub
            </Link>
            <span className="hidden h-5 w-px bg-border sm:block" />
            <AcademicStatusBadge
              label="Session"
              status={currentSession?.status || (currentSession ? "ready" : "not configured")}
              helper={currentSession?.name || ""}
            />
            <AcademicStatusBadge
              label="Term"
              status={currentTerm?.status || (currentTerm ? "ready" : "not configured")}
              helper={currentTerm?.display_name || currentTerm?.name || ""}
            />
          </div>
          {workflow === "report-cards" && (
            <Link to="/admin/academic/report-cards/school-stamp" state={{ search: searchParams.toString() }}
              className="inline-flex min-h-9 items-center gap-2 self-start rounded-lg border border-primary/30 bg-primary-soft px-3 text-sm font-semibold text-primary hover:border-primary">
              <Stamp aria-hidden="true" className="h-4 w-4" />
              School Stamp
            </Link>
          )}
          {showJobs ? (
            <Link
              to={`/admin/academic/${workflow}/jobs`}
              className="inline-flex min-h-9 items-center gap-2 self-start rounded-lg border border-border px-3 text-sm font-semibold text-text hover:bg-surface-muted"
            >
              <ListTodo aria-hidden="true" className="h-4 w-4" />
              {workflow === "results" ? "Result Jobs" : "Report Card Jobs"}
            </Link>
          ) : null}
          {loading ? (
            <Badge variant="default">
              <RefreshCw className="mr-1 h-3.5 w-3.5 animate-spin" />
              Refreshing
            </Badge>
          ) : null}
        </div>

        {["sessions", "terms"].includes(workflow) ? (
          <div className="rounded-xl border border-border/70 bg-surface px-3 py-3">
            <AcademicLifecycleStepper
              steps={lifecycleSteps}
              current={
                workflow === "sessions"
                  ? currentSession?.status || "draft"
                  : currentTerm?.status || "draft"
              }
            />
          </div>
        ) : null}

        {visibleTabs.length > 1 ? (
          <div
            data-academic-workflow-switcher="true"
            className="overflow-x-auto border-b border-border/70 pb-2 pt-0.5"
          >
            <div className="flex w-max min-w-full gap-2 px-1 sm:gap-3">
              {visibleTabs.map((tab) => tab.to ? (
                <Link key={tab.id} to={tab.to}
                  className="inline-flex min-h-10 shrink-0 items-center whitespace-nowrap rounded-lg border border-transparent px-3 py-2 text-sm font-semibold text-text-muted hover:bg-surface-muted hover:text-text">
                  {tab.label}
                </Link>
              ) : (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => selectTab(tab.id)}
                  className={cn(
                    "min-h-10 shrink-0 whitespace-nowrap rounded-lg border px-3 py-2 text-sm font-semibold transition sm:px-3.5",
                    activeTab === tab.id
                      ? "border-primary/20 bg-primary-soft text-primary"
                      : "border-transparent text-text-muted hover:bg-surface-muted hover:text-text",
                  )}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {children(activeTab)}
      </section>
      <AcademicOrbitNavigator currentWorkflow={workflow} workflows={availableWorkflows} />
    </DashboardLayout>
  );
}

export default AcademicWorkflowShell;
