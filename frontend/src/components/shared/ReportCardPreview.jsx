import { ArrowLeft } from "lucide-react";
import { useEffect, useRef } from "react";
import Button from "../ui/Button";
import Badge from "../ui/Badge";
import LoadingState from "./LoadingState";
import ReportCardDocumentActions from "./ReportCardDocumentActions";
import { cleanText } from "../../utils/academicDashboard";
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

function SubjectMarks({ lines }) {
  if (!lines.length) return <p className="text-sm text-text-muted">No subject marks on this report.</p>;

  return (
    <>
      <div className="report-preview-subject-list grid gap-3 lg:hidden">
        {lines.map((line, index) => (
          <section key={subjectKey(line, index)} className="min-w-0 rounded-xl border border-border p-4">
            <h4 className="break-words font-semibold">{cleanText(line.subject_name, "Subject")}</h4>
            {line.teacher_name && <p className="mt-1 break-words text-xs text-text-muted">{line.teacher_name}</p>}
            <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 sm:grid-cols-3">
              {(line.components || []).map((component, i) => (
                <Datum key={component.assessment_component_id || i} label={component.name}
                  value={mark(component.score, component.maximum_score)} />
              ))}
              <Datum label="Total" value={line.total_score} />
              <Datum label="Grade" value={line.grade} />
              <Datum label="Remark" value={line.remark} />
            </dl>
          </section>
        ))}
      </div>
      <div className="report-preview-subject-table hidden lg:block">
        <table className="w-full table-fixed border-collapse text-left text-sm">
          <thead className="border-b border-border bg-surface-muted">
            <tr>
              <th scope="col" className="w-[25%] p-3">Subject</th>
              <th scope="col" className="w-[37%] p-3">Assessment marks</th>
              <th scope="col" className="w-[10%] p-3">Total</th>
              <th scope="col" className="w-[10%] p-3">Grade</th>
              <th scope="col" className="w-[18%] p-3">Remark</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line, index) => (
              <tr key={subjectKey(line, index)} className="border-b border-border align-top">
                <th scope="row" className="break-words p-3">
                  {cleanText(line.subject_name, "Subject")}
                  {line.teacher_name && <span className="mt-1 block text-xs font-normal text-text-muted">{line.teacher_name}</span>}
                </th>
                <td className="break-words p-3">
                  {(line.components || []).length
                    ? line.components.map((component) => `${component.name}: ${mark(component.score, component.maximum_score)}`).join(" · ")
                    : "–"}
                </td>
                <td className="break-words p-3 font-semibold">{cleanText(line.total_score, "–")}</td>
                <td className="break-words p-3">{cleanText(line.grade, "–")}</td>
                <td className="break-words p-3">{cleanText(line.remark, "–")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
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
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Button ref={back} type="button" variant="outline" onClick={onBack}>
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to report cards
        </Button>
        {card && (
          <div className="flex flex-wrap items-center gap-2">
            {actions}
            <ReportCardDocumentActions role={role} cardId={card.id} childId={childId} onPrint={() => window.print()} />
          </div>
        )}
      </div>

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
