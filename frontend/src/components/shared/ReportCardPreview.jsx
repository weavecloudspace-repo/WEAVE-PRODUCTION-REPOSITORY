import { useCallback, useEffect, useRef, useState } from "react";
import useStampImage from "./useStampImage.js";
import { stampCaption } from "../../utils/schoolStamp.js";
import Badge from "../ui/Badge";
import LoadingState from "./LoadingState";
import PageBackAction from "./PageBackAction";
import ReportCardDocumentActions from "./ReportCardDocumentActions";
import { cleanText } from "../../utils/academicDashboard";
import {
  assessmentColumnGroups,
  buildAssessmentMatrix,
  formatAssessmentCell,
} from "../../utils/assessmentMatrix.js";
import { reportCardIdentity } from "../../utils/reportCardIdentity.js";
import { formatScoreWithMaximum, reportLineMaximum } from "../../utils/scoreDisplay.js";
import { reportImageUrl } from "./reportImageUrl.js";
import { isReportImage } from "../../utils/reportCardImages.js";
import { reportCardService } from "../../services/reportCardService.js";
import "./reportCardPreview.css";

function ReportImage({ src, kind, alt, onSettled, loadFallback }) {
  const [failed, setFailed] = useState(false);
  const [fallbackSrc, setFallbackSrc] = useState(null);
  const finished = useRef(false);
  const fallbackRequest = useRef(null);
  const objectUrl = useRef(null);

  const complete = useCallback((loaded) => {
    if (finished.current) return;
    finished.current = true;
    fallbackRequest.current?.abort();
    if (!loaded) setFailed(true);
    onSettled(kind, src);
  }, [kind, onSettled, src]);

  const requestFallback = useCallback(async () => {
    if (finished.current || fallbackRequest.current) return;
    const controller = new AbortController();
    fallbackRequest.current = controller;
    try {
      const blob = await loadFallback(kind, { signal: controller.signal });
      if (controller.signal.aborted || finished.current) return;
      if (!isReportImage(blob)) {
        complete(false);
        return;
      }
      objectUrl.current = URL.createObjectURL(blob);
      setFallbackSrc(objectUrl.current);
    } catch {
      if (!controller.signal.aborted) complete(false);
    }
  }, [complete, kind, loadFallback]);

  useEffect(() => {
    const tryFallback = window.setTimeout(requestFallback, 2500);
    const stop = window.setTimeout(() => complete(false), 6500);
    return () => {
      window.clearTimeout(tryFallback);
      window.clearTimeout(stop);
      fallbackRequest.current?.abort();
      if (objectUrl.current) URL.revokeObjectURL(objectUrl.current);
    };
  }, [complete, requestFallback]);

  return failed ? null : (
    <img
      src={fallbackSrc || src}
      alt={alt}
      className={kind === "logo" ? "report-preview-logo" : "report-preview-photo"}
      referrerPolicy="no-referrer"
      onLoad={(event) => { if (event.currentTarget.naturalWidth) complete(true); }}
      onError={fallbackSrc ? () => complete(false) : requestFallback}
    />
  );
}

function IdentityRow({ label, value }) {
  return (
    <div className="report-preview-detail-row">
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}

function subjectKey(line, index) {
  return line.id || line.subject_id || `${line.subject_name}-${index}`;
}

function AssessmentTable({ columns, rows, continuation }) {
  return (
    <table
      className="report-preview-marks w-full border-collapse text-left text-sm"
      style={{ "--report-marks-width": `${350 + columns.length * 86}px` }}
    >
      <caption className={continuation ? "mb-1 text-left text-xs font-semibold" : "sr-only"}>
        {continuation ? "Subject marks (continued)" : "Marks by assessment component"}
      </caption>
      <thead className="border-b border-border bg-surface-muted">
        <tr>
          <th scope="col" className="min-w-28 break-words px-3 py-2">Subject</th>
          {columns.map(({ key, label }) => (
            <th key={key} scope="col" className="break-words px-3 py-2 text-right">{cleanText(label)}</th>
          ))}
          <th scope="col" className="px-3 py-2 text-right">Total</th>
          <th scope="col" className="px-3 py-2 text-center">Grade</th>
          <th scope="col" className="break-words px-3 py-2">Remark</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(({ line, cells }, index) => (
          <tr key={subjectKey(line, index)} className="border-b border-border align-top">
            <th scope="row" className="break-words px-3 py-2">
              {cleanText(line.subject_name, "Subject")}
              {line.teacher_name && <span className="mt-1 block text-xs font-normal text-text-muted">{line.teacher_name}</span>}
            </th>
            {cells.map((cell, i) => (
              <td key={columns[i].key} className="whitespace-nowrap px-3 py-2 text-right tabular-nums">
                {formatAssessmentCell(cell)}
              </td>
            ))}
            <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums">{formatScoreWithMaximum(line.total_score, reportLineMaximum(line))}</td>
            <td className="px-3 py-2 text-center">{cleanText(line.grade, "—")}</td>
            <td className="break-words px-3 py-2">{cleanText(line.remark, "—")}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function SubjectMarks({ lines }) {
  if (!lines.length) return <p className="text-sm text-text-muted">No subject marks on this report.</p>;

  const matrix = buildAssessmentMatrix(lines);
  const groups = assessmentColumnGroups(matrix);
  return (
    <>
      <div
        className={`report-preview-subject-table overflow-x-auto rounded-lg border border-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${groups.length > 1 ? "report-preview-screen-marks" : ""}`}
        role="region"
        aria-label="Subject marks table; scroll horizontally for more columns if needed"
        tabIndex={0}
      >
        <AssessmentTable {...matrix} />
      </div>
      {groups.length > 1 && (
        <div className="report-preview-print-only" aria-hidden="true">
          {groups.map((group, i) => <AssessmentTable key={group.columns[0].key} {...group} continuation={i > 0} />)}
        </div>
      )}
    </>
  );
}

export default function ReportCardPreview({ role, childId, card, error, loading, onBack, actions }) {
  const lines = Array.isArray(card?.lines) ? card.lines : [];
  const studentPhoto = reportImageUrl(card?.student_passport_photo_url);
  const logo = reportImageUrl(card?.school_logo_url);
  const [settled, setSettled] = useState({});
  const reportId = card?.id;
  const loadFallback = useCallback((kind, options) =>
    reportCardService.getReportImage(role, reportId, childId, kind, options), [childId, reportId, role]);
  const loadStamp = useCallback((signal) => loadFallback("stamp", { signal }), [loadFallback]);
  const stamp = useStampImage(card?.has_school_stamp ? JSON.stringify([role, childId, reportId, card.status, card.updated_at]) : null, loadStamp);
  const settleMedia = useCallback((kind, src) => setSettled((current) =>
    current[kind] === src ? current : { ...current, [kind]: src }), []);
  const printPending = Boolean(
    (card?.has_school_stamp && !stamp.url) || (logo && settled.logo !== logo) || (studentPhoto && settled.passport !== studentPhoto),
  );
  const preview = useRef(null);
  useEffect(() => {
    // Announce the new view without styling an action as if it was selected.
    if (document.activeElement === document.body) {
      preview.current?.focus({ preventScroll: true });
    }
  }, []);

  return (
    <section ref={preview} tabIndex={-1} className="min-w-0 space-y-4 focus:outline-none" aria-label="Report card preview">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <PageBackAction onClick={onBack}>Back to report cards</PageBackAction>
        {card && (
          <div className="flex flex-wrap items-center gap-2">
            {actions}
            <ReportCardDocumentActions stamp={stamp} role={role} card={card} childId={childId} printPending={printPending} onPrint={() => window.print()} />
          </div>
        )}
      </header>

      {loading && <LoadingState label="Loading report card…" />}
      {error && <p role="alert" className="rounded-xl border border-error/30 bg-error-soft px-4 py-3 text-error">{error}</p>}
      {card && (
        <article className="report-preview-document min-w-0 rounded-xl border border-border bg-surface text-text">
          <header className="report-preview-brand-header flex items-start gap-3 border-b border-border p-4 sm:gap-4 sm:p-6">
            {logo && <ReportImage key={`${reportId}:logo:${logo}`} kind="logo" src={logo} alt="School logo" onSettled={settleMedia} loadFallback={loadFallback} />}
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">Termly academic report</p>
              <h2 className="mt-1 break-words text-xl font-semibold sm:text-2xl">{cleanText(card.school_name, "School report card")}</h2>
              {card.school_address && <p className="mt-1 break-words text-sm text-text-muted">{card.school_address}</p>}
              <p className="mt-2 break-words text-sm text-text-muted">
                {cleanText(card.academic_session_name, "Session")} · {cleanText(card.academic_term_name, "Term")} · Version {card.version ?? 1}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <Badge variant={card.status === "published" && !card.superseded_at ? "success" : "default"}>{cleanText(card.status)}</Badge>
                {card.superseded_at ? <Badge variant="default">Superseded</Badge> : card.is_outdated && card.status !== "archived" ? <Badge variant="warning">Outdated</Badge> : null}
              </div>
            </div>
            {studentPhoto && (
              <ReportImage key={`${reportId}:passport:${studentPhoto}`} kind="passport" src={studentPhoto} alt="Student passport photograph" onSettled={settleMedia} loadFallback={loadFallback} />
            )}
          </header>

          <section className="report-preview-identity border-b border-border p-4 sm:p-6" aria-label="Student details">
            <div className="report-preview-detail-grid">
              {reportCardIdentity(card).map((group) => (
                <dl key={group[0].label} className="report-preview-detail-group">
                  {group.map((field) => <IdentityRow key={field.label} {...field} />)}
                </dl>
              ))}
            </div>
          </section>

          <section className="min-w-0 border-b border-border p-4 sm:p-6">
            <h3 className="mb-3 font-semibold">Subject marks</h3>
            <SubjectMarks lines={lines} />
          </section>

          <section className="grid gap-4 p-4 sm:grid-cols-2 sm:p-6">
            <div className="min-w-0">
              <h3 className="font-semibold">Class teacher comment</h3>
              <p className="mt-2 whitespace-pre-wrap break-words text-sm text-text-muted">{card.class_teacher_comment || "No comment recorded."}</p>
            </div>
            <div className="min-w-0">
              <h3 className="font-semibold">Principal comment</h3>
              <p className="mt-2 whitespace-pre-wrap break-words text-sm text-text-muted">{card.principal_comment || "No comment recorded."}</p>
              {card.has_school_stamp && (
                <div className="mt-4 break-inside-avoid rounded-lg bg-white p-3 text-center text-sm text-slate-900">
                  {stamp.failed ? (
                    <button type="button" className="underline" onClick={stamp.retry}>School stamp unavailable. Retry</button>
                  ) : stamp.url ? (
                    <>
                      <img src={stamp.url} alt="School stamp" className="mx-auto max-h-28 max-w-full object-contain" />
                      <p className="mt-2 font-bold">{stampCaption(card.school_stamp_date)}</p>
                    </>
                  ) : <span role="status">Loading school stamp…</span>}
                </div>
              )}
            </div>
          </section>
        </article>
      )}
    </section>
  );
}
