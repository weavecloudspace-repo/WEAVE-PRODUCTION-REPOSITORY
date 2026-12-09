import FilterListFeedback from "../../components/shared/FilterListFeedback";
import { useEffect, useMemo, useState } from "react";
import { useDashboardStartupPending } from "../../components/layout/dashboardStartupContext";
import { FileText } from "lucide-react";
import DashboardLayout from "../../components/layout/DashboardLayout";
import Card from "../../components/ui/Card";
import EmptyState from "../../components/shared/EmptyState";
import LoadingState from "../../components/shared/LoadingState";
import ReportCardListItem from "../../components/shared/ReportCardListItem";
import ReportCardPreview from "../../components/shared/ReportCardPreview";
import useReportCardPreview from "../../components/shared/useReportCardPreview";
import ReportCardPeriodFilters from "../../components/shared/ReportCardPeriodFilters";
import { filterReportCardsByPeriod } from "../../utils/reportCardPeriodFilters";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";
import { cleanText } from "../../utils/academicDashboard";
import ParentChildSelector from "./ParentChildSelector";
import useParentChildren from "./useParentChildren";

function ParentReportCardsPage() {
  const {
    children,
    selectedChildId,
    selectedChildRecord,
    setSelectedChildId,
    isLoading,
    loadError,
    setLoadError,
  } = useParentChildren();
  const [reportCards, setReportCards] = useState([]);
  const preview = useReportCardPreview("parent");
  const [isLoadingCards, setIsLoadingCards] = useState(false);
  const [settledAcademicsChildId, setSettledAcademicsChildId] = useState("");
  const [sessionFilter, setSessionFilter] = useState("");
  const [termFilter, setTermFilter] = useState("");
  const filteredReportCards = useMemo(
    () => filterReportCardsByPeriod(reportCards, sessionFilter, termFilter),
    [reportCards, sessionFilter, termFilter],
  );

  const selectedChildAcademicLabel = useMemo(() => {
    const latestCard = reportCards[0];
    const session = latestCard?.academic_session_name;
    const term = latestCard?.academic_term_name;
    return [session, cleanText(term, "")].filter(Boolean).join(" / ") || "-";
  }, [reportCards]);

  useEffect(() => {
    let mounted = true;

    async function loadReportCards() {
      if (!selectedChildId) {
        setReportCards([]);
        return;
      }

      setIsLoadingCards(true);

      try {
        const response = await reportCardService.listChildReportCards(selectedChildId);
        if (!mounted) return;
        setReportCards(response?.items || []);
        setSessionFilter("");
        setTermFilter("");
      } catch (error) {
        if (!mounted) return;
        setReportCards([]);
        setLoadError(getErrorMessage(error, "Failed to load report cards."));
      } finally {
        if (mounted) {
          setSettledAcademicsChildId(selectedChildId);
          setIsLoadingCards(false);
        }
      }
    }

    loadReportCards();

    return () => {
      mounted = false;
    };
  }, [selectedChildId, setLoadError]);

  useDashboardStartupPending(
    isLoading || Boolean(selectedChildId && settledAcademicsChildId !== selectedChildId),
    "Loading report cards...",
  );

  if (preview.cardId) {
    return (
      <DashboardLayout role="parent" title="Report card preview">
        <ReportCardPreview role="parent" childId={preview.childId} card={preview.card}
          loading={preview.loading} error={preview.error} onBack={preview.close} />
      </DashboardLayout>
    );
  }

  if (isLoading) {
    return (
      <DashboardLayout role="parent" title="Report Cards">
        <LoadingState label="Loading report cards..." startup />
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout
      role="parent"
      title="Report Cards"
      description="Published term reports for the selected child, with print and download available."
    >
      {loadError && (
        <div className="rounded-[1.35rem] border border-error/30 bg-error-soft px-4 py-3 text-sm font-medium text-error">
          {loadError}
        </div>
      )}

      <Card className="p-5 sm:p-6">
        <ParentChildSelector
          linkedChildren={children}
          selectedChildId={selectedChildId}
          onSelectChild={setSelectedChildId}
          academicLabel={selectedChildAcademicLabel}
          showCards={false}
        />
      </Card>

      {!selectedChildRecord && (
        <Card className="p-5 sm:p-6">
          <EmptyState
            icon={FileText}
            title="Select a linked child"
            description="Choose an approved student to view their published report cards."
          />
        </Card>
      )}

      {selectedChildRecord && isLoadingCards && (
        <FilterListFeedback updating label="Updating report cards…" />
      )}

      {selectedChildRecord && !isLoadingCards && reportCards.length > 0 && (
        <Card className="p-5 sm:p-6">
          <div className="mb-4">
            <h2 className="text-base font-semibold text-text">Filter report cards</h2>
            <p className="mt-1 text-sm text-text-muted">Choose the session and term you want to review for this child.</p>
          </div>
          <ReportCardPeriodFilters
            cards={reportCards}
            sessionId={sessionFilter}
            termId={termFilter}
            onSessionChange={setSessionFilter}
            onTermChange={setTermFilter}
          />
        </Card>
      )}

      {selectedChildRecord && !isLoadingCards && reportCards.length === 0 && (
        <Card className="p-5 sm:p-6">
          <EmptyState
            icon={FileText}
            title="No report cards available"
            description="Published report cards will appear here when the school releases them."
          />
        </Card>
      )}

      {selectedChildRecord && !isLoadingCards && reportCards.length > 0 && filteredReportCards.length === 0 && (
        <Card className="p-5 sm:p-6">
          <EmptyState icon={FileText} title="No report cards match these filters" description="Choose another academic session or term." />
        </Card>
      )}

      {selectedChildRecord && !isLoadingCards && filteredReportCards.length > 0 && (
        <section className="space-y-4">
          {filteredReportCards.map((card) => (
            <ReportCardListItem key={card.id} card={card} onPreview={() => preview.open(card.id, selectedChildId)} />
          ))}
        </section>
      )}
    </DashboardLayout>
  );
}

export default ParentReportCardsPage;
