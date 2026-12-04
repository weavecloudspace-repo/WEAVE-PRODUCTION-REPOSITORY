import { Download, Printer, Share2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import Button from "../ui/Button";
import { getErrorMessage } from "../../services/api";
import { reportCardService } from "../../services/reportCardService";
import {
  canShareReportCardPdf,
  createReportCardPdfFile,
  isStandaloneReportContext,
} from "../../utils/reportCardPdf.js";

function downloadReportCard(role, cardId, childId, options) {
  if (role === "parent" && childId) {
    return reportCardService.downloadChildReportCardPdf(childId, cardId, options);
  }
  if (role === "student") return reportCardService.downloadMyReportCardPdf(cardId, options);
  if (role === "admin" || role === "tenant_admin") {
    return reportCardService.downloadAdminReportCardPdf(cardId, options);
  }
  throw new Error("A PDF download is not available for this report.");
}

function DocumentActions({ role, cardId, childId, onPrint }) {
  const [pdf, setPdf] = useState(null);
  const [preparing, setPreparing] = useState(false);
  const [sharing, setSharing] = useState(false);
  const [error, setError] = useState("");
  const request = useRef(null);
  const objectUrl = useRef(null);

  useEffect(() => () => {
    request.current?.abort();
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
  }, []);

  async function preparePdf() {
    if (!cardId || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPreparing(true);
    setError("");
    try {
      const blob = await downloadReportCard(role, cardId, childId, { signal: controller.signal });
      if (controller.signal.aborted) return;
      const file = createReportCardPdfFile(blob);
      const url = URL.createObjectURL(file);
      objectUrl.current = url;
      setPdf({ file, url });
    } catch (err) {
      if (!controller.signal.aborted) setError(getErrorMessage(err, "Could not prepare the report PDF."));
    } finally {
      if (request.current === controller) request.current = null;
      if (!controller.signal.aborted) setPreparing(false);
    }
  }

  async function sharePdf() {
    if (!canShareReportCardPdf(pdf?.file)) return;
    setSharing(true);
    setError("");
    try {
      // Call on the user's click, before any asynchronous fetch or file preparation.
      await navigator.share({ files: [pdf.file] });
    } catch (err) {
      if (err.name !== "AbortError") setError("Could not share the PDF. Use Download PDF instead.");
    } finally {
      setSharing(false);
    }
  }

  return (
    <div className="print:hidden">
      <div className="flex flex-wrap items-center gap-2">
        {!pdf ? (
          <Button type="button" variant="outline" onClick={preparePdf} disabled={preparing || !cardId}>
            <Download aria-hidden="true" className="h-4 w-4" /> {preparing ? "Preparing PDF…" : "Prepare PDF"}
          </Button>
        ) : (
          <>
            <a className="btn-base min-h-10 border border-border/80 bg-surface px-4 py-2 text-sm text-text-soft" href={pdf.url} download={pdf.file.name}>
              <Download aria-hidden="true" className="h-4 w-4" /> Download PDF
            </a>
            {canShareReportCardPdf(pdf.file) && (
              <Button type="button" onClick={sharePdf} disabled={sharing}>
                <Share2 aria-hidden="true" className="h-4 w-4" /> Save or share PDF
              </Button>
            )}
          </>
        )}
        {onPrint && !isStandaloneReportContext() && (
          <Button type="button" variant="outline" onClick={onPrint}>
            <Printer aria-hidden="true" className="h-4 w-4" /> Print
          </Button>
        )}
      </div>
      {pdf && <p role="status" className="sr-only">Report PDF ready.</p>}
      {error && <p role="alert" className="mt-2 text-sm text-error">{error}</p>}
    </div>
  );
}

export default function ReportCardDocumentActions(props) {
  const { role, cardId, childId } = props;
  return <DocumentActions key={`${role}:${childId || ""}:${cardId}`} {...props} />;
}
