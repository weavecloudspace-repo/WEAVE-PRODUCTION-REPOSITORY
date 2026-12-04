import { useEffect, useRef } from "react";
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
import "./reportCardPreview.css";

const mark = (score, maximum) =>
  maximum == null ? cleanText(score, "–") : `${cleanText(score, "–")}/${maximum}`;

function Datum({ label, value }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-semibold text-text-muted">{label}</dt>
      <dd className="mt-1 break-words font-semibold">{cleanText(value, "–")}</dd>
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
            <td className="whitespace-nowrap px-3 py-2 text-right font-semibold tabular-nums">{cleanText(line.total_score, "—")}</td>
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
  const studentPhoto = role !== "admin" ? card?.student_passport_photo_url : null;
  const back = useRef(null);
  useEffect(() => back.current?.focus({ preventScroll: true }), []);

  return (
    <section className="min-w-0 space-y-4" aria-label="Report card preview">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-3">
        <PageBackAction ref={back} onClick={onBack}>Back to report cards</PageBackAction>
        {card && (
          <div className="flex flex-wrap items-center gap-2">
            {actions}
            <ReportCardDocumentActions role={role} card={card} childId={childId} onPrint={() => window.print()} />
          </div>
        )}
      </header>

      {loading && <LoadingState label="Loading report card…" />}
      {error && <p role="alert" className="rounded-xl border border-error/30 bg-error-soft px-4 py-3 text-error">{error}</p>}
      {card && (
        <article className="report-preview-document min-w-0 rounded-xl border border-border bg-surface text-text">
          <header className="flex flex-wrap items-start gap-4 border-b border-border p-4 sm:p-6">
            {card.school_logo_url && <img src={card.school_logo_url} alt="" className="h-14 w-14 shrink-0 object-contain" />}
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold uppercase tracking-wider text-text-muted">Termly academic report</p>
              <h2 className="mt-1 break-words text-xl font-semibold sm:text-2xl">{cleanText(card.school_name, "School report card")}</h2>
              {card.school_address && <p className="mt-1 break-words text-sm text-text-muted">{card.school_address}</p>}
              <p className="mt-2 break-words text-sm text-text-muted">
                {cleanText(card.academic_session_name, "Session")} · {cleanText(card.academic_term_name, "Term")} · Version {card.version ?? 1}
              </p>
            </div>
            <Badge variant={card.status === "published" ? "success" : "default"}>{cleanText(card.status)}</Badge>
            {card.is_outdated && <Badge variant="warning">Outdated</Badge>}
          </header>

          {role !== "admin" && (
            <div className="report-preview-print-only">
              {studentPhoto ? (
                <img src={studentPhoto} alt="Student passport" className="report-preview-photo" />
              ) : (
                <span role="img" aria-label="Student photo not provided" className="report-preview-photo" />
              )}
            </div>
          )}

          <dl className="grid grid-cols-2 gap-4 border-b border-border p-4 text-sm sm:grid-cols-4 sm:p-6">
            <Datum label="Student" value={card.student_name} />
            <Datum label="Admission number" value={card.admission_number} />
            <Datum label="Class" value={[card.class_name, card.class_arm].filter(Boolean).join(" ")} />
            <Datum label="Department" value={card.department_name || "General"} />
            <Datum label="Average" value={card.average_score != null ? `${card.average_score}%` : null} />
            <Datum label="Total score" value={card.total_score} />
            <Datum label="Class position" value={card.position == null ? null : mark(card.position, card.position_out_of)} />
            <Datum label="Class teacher" value={card.class_teacher_name} />
          </dl>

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
            </div>
          </section>
          {role !== "admin" && (
            <div className="report-preview-print-only report-preview-signatures">
              <span>Class teacher signature</span>
              <span>Principal signature</span>
            </div>
          )}
        </article>
      )}
    </section>
  );
}
