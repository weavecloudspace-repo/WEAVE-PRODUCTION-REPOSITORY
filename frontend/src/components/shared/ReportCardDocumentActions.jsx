import { Download, Printer, Share2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import Button from "../ui/Button";
import { reportCardService } from "../../services/reportCardService.js";
import { reportImageUrl } from "./reportImageUrl.js";
import {
  canShareReportCardPdf,
  createReportCardPdfFile,
  isStandaloneReportContext,
} from "../../utils/reportCardPdf.js";

function DocumentActions({ card, role, childId, onPrint, printPending, stamp }) {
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
    if (!card?.id || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setPreparing(true);
    setError("");
    try {
      const [{ renderReportCardPdf }, { loadReportCardImages }] = await Promise.all([
        import("../../utils/renderReportCardPdf.js"),
        import("../../utils/reportCardImages.js"),
      ]);
      if (controller.signal.aborted) return;
      const { images, missing } = await loadReportCardImages(card, {
        signal: controller.signal,
        stampBlob: stamp?.blob,
        resolveUrl: reportImageUrl,
        fallback: (kind, options) => reportCardService.getReportImage(role, card.id, childId, kind, options),
      });
      if (controller.signal.aborted) return;
      const blob = await renderReportCardPdf(card, images);
      if (controller.signal.aborted) return;
      const file = createReportCardPdfFile(blob);
      const url = URL.createObjectURL(file);
      objectUrl.current = url;
      setPdf({ file, url, missing });
    } catch {
      if (!controller.signal.aborted) setError("Could not prepare the report PDF. Try again.");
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
        {onPrint && !isStandaloneReportContext() && (
          <Button type="button" onClick={onPrint} disabled={printPending}>
            <Printer aria-hidden="true" className="h-4 w-4" /> {printPending ? "Loading photos…" : "Print"}
          </Button>
        )}
        {!pdf ? (
          <Button type="button" variant="outline" onClick={preparePdf} disabled={preparing || !card?.id || (card.has_school_stamp && !stamp?.blob)}>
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
      </div>
      {pdf && <p role="status" className={pdf.missing.length ? "mt-2 text-sm text-text-muted" : "sr-only"}>
        {pdf.missing.length ? `PDF ready without the ${pdf.missing.join(" and ")}.` : "Report PDF ready."}
      </p>}
      {error && <p role="alert" className="mt-2 text-sm text-error">{error}</p>}
    </div>
  );
}

export default function ReportCardDocumentActions(props) {
  const { role, card, childId } = props;
  if (role === "teacher") return null;
  const key = JSON.stringify([
    role, childId, card?.id, card?.version, card?.updated_at, card?.is_outdated,
    card?.school_logo_url, card?.student_passport_photo_url, props.stamp?.url, card?.school_stamp_date,
  ]);
  return <DocumentActions key={key} {...props} />;
}
