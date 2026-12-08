import { useEffect, useMemo, useState } from "react";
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

function StudentReportCardsPage() {
  const [reportCards, setReportCards] = useState([]);
  const preview = useReportCardPreview("student");
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [sessionFilter, setSessionFilter] = useState("");
  const [termFilter, setTermFilter] = useState("");
  const filteredReportCards = useMemo(
    () => filterReportCardsByPeriod(reportCards, sessionFilter, termFilter),
    [reportCards, sessionFilter, termFilter],
  );

  useEffect(() => {
    let mounted = true;

    async function loadReportCards() {
      setIsLoading(true);
      setLoadError(null);

      try {
        const response = await reportCardService.listMyReportCards();
        if (!mounted) return;
        setReportCards(response?.items || []);
      } catch (error) {
        if (mounted) setLoadError(getErrorMessage(error, "Failed to load report cards."));
      } finally {
        if (mounted) setIsLoading(false);
      }
    }

    loadReportCards();

    return () => {
      mounted = false;
    };
  }, []);

  if (preview.cardId) {
    return (
      <DashboardLayout role="student" title="Report card preview">
        <ReportCardPreview role="student" childId={preview.childId} card={preview.card}
          loading={preview.loading} error={preview.error} onBack={preview.close} />
      </DashboardLayout>
    );
  }

  if (isLoading) {
    return (
      <DashboardLayout role="student" title="Report Cards">
        <LoadingState label="Loading report cards..." startup />
      </DashboardLayout>
    );
  }

  return (
    <DashboardLayout
      role="student"
      title="Report Cards"
      description="Published term reports arranged for reading first, with print and download still available."
    >
      {loadError && (
        <div className="rounded-[1.35rem] border border-error/30 bg-error-soft px-4 py-3 text-sm font-medium text-error">
          {loadError}
        </div>
      )}

      {!loadError && reportCards.length > 0 && (
        <Card className="p-5 sm:p-6">
          <div className="mb-4">
            <h2 className="text-base font-semibold text-text">Filter report cards</h2>
            <p className="mt-1 text-sm text-text-muted">Choose a session and term to find an older published report quickly.</p>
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

      {!loadError && reportCards.length === 0 && (
        <Card className="p-5 sm:p-6">
          <EmptyState
            icon={FileText}
            title="No report cards available"
            description="Published report cards will appear here when your school releases them."
          />
        </Card>
      )}

      {!loadError && reportCards.length > 0 && filteredReportCards.length === 0 && (
        <Card className="p-5 sm:p-6">
          <EmptyState icon={FileText} title="No report cards match these filters" description="Choose another academic session or term." />
        </Card>
      )}

      {!loadError && filteredReportCards.length > 0 && (
        <section className="space-y-4">
          {filteredReportCards.map((card) => (
            <ReportCardListItem key={card.id} card={card} onPreview={() => preview.open(card.id)} />
          ))}
        </section>
      )}
    </DashboardLayout>
  );
}

export default StudentReportCardsPage;
