import { formatNormalizedScore } from "../../utils/scoreDisplay.js";
import { Eye, FileText } from "lucide-react";
import Card from "../ui/Card";
import Badge from "../ui/Badge";
import Button from "../ui/Button";
import { cleanText } from "../../utils/academicDashboard";

export default function ReportCardListItem({ card, onPreview }) {
  const term = cleanText(card.academic_term_name, "Term");
  const session = cleanText(card.academic_session_name, "Session");
  return (
    <Card className="flex min-w-0 flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6">
      <div className="flex min-w-0 gap-3">
        <FileText className="mt-1 h-5 w-5 shrink-0 text-primary" aria-hidden="true" />
        <div className="min-w-0">
          <h2 className="break-words text-base font-semibold text-text">{session} / {term}</h2>
          <p className="mt-1 break-words text-sm text-text-muted">
            Average {formatNormalizedScore(card.average_score, "–")}
            {card.position != null ? ` · Position ${card.position}` : ""}
          </p>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="success">{cleanText(card.status, "Published")}</Badge>
        <Button type="button" variant="outline" onClick={onPreview} aria-label={`Preview report for ${session} / ${term}`}>
          <Eye className="h-4 w-4" aria-hidden="true" /> Preview report
        </Button>
      </div>
    </Card>
  );
}
