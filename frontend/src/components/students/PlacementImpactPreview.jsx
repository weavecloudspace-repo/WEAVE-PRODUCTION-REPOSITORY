import { ArrowRight, BookOpen, CheckCircle2, Clock3, Info, MinusCircle } from "lucide-react";
import Badge from "../ui/Badge";
import { buildPlacementSubjectGroups, resultImpactLabel } from "./placementPreview";

export function PlacementPath({ studentName, sourceClass, destinationClass, effectiveDate }) {
  return (
    <div className="rounded-xl border border-border bg-surface-muted/25 p-3 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <p className="font-semibold text-text break-words">{studentName}</p>
        <p className="text-xs text-text-muted">Effective {effectiveDate}</p>
      </div>
      <div className="mt-3 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-3 border-t border-border/70 pt-3 text-sm">
        <div className="min-w-0">
          <p className="text-xs text-text-muted">Current placement</p>
          <p className="mt-1 break-words font-semibold text-text">{sourceClass}</p>
        </div>
        <ArrowRight className="h-5 w-5 text-text-muted" aria-hidden="true" />
        <div className="min-w-0">
          <p className="text-xs text-text-muted">Destination</p>
          <p className="mt-1 break-words font-semibold text-text">{destinationClass}</p>
        </div>
      </div>
    </div>
  );
}

const groupStyles = {
  applicable: { icon: CheckCircle2, heading: "bg-success/10 text-success", badge: "success" },
  historical: { icon: Clock3, heading: "bg-warning-soft/40 text-warning", badge: "warning" },
  unscored: { icon: MinusCircle, heading: "bg-surface-muted/60 text-text-soft", badge: "default" },
};

function SubjectGroup({ group, sourceClass, destinationClass }) {
  const { icon: Icon, heading, badge } = groupStyles[group.id];
  return (
    <section className="overflow-hidden rounded-xl border border-border">
      <div className={`flex items-center gap-2 px-3 py-2.5 ${heading}`}>
        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
        <h3 className="text-sm font-semibold">{group.label} ({group.rows.length})</h3>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_1.25rem_minmax(0,1fr)] gap-2 border-b border-border/70 px-3 py-2 text-xs font-medium text-text-muted sm:grid-cols-[minmax(0,1fr)_1.25rem_minmax(0,1fr)_8.5rem]">
        <span className="break-words">{sourceClass}</span>
        <span aria-hidden="true" />
        <span className="break-words">{destinationClass}</span>
        <span className="hidden sm:block">Outcome</span>
      </div>
      <ul className="divide-y divide-border/70">
        {group.rows.map((row) => (
          <li key={row.id} className="grid grid-cols-[minmax(0,1fr)_1.25rem_minmax(0,1fr)] items-center gap-x-2 gap-y-1.5 px-3 py-2.5 text-sm sm:grid-cols-[minmax(0,1fr)_1.25rem_minmax(0,1fr)_8.5rem]">
            <span className="min-w-0 break-words text-text">{row.source}</span>
            <ArrowRight className="h-4 w-4 justify-self-center text-text-muted" aria-hidden="true" />
            <span className="min-w-0 break-words text-text-soft">{row.destination}</span>
            <span className="col-start-3 justify-self-start sm:col-start-4">
              <Badge variant={row.status === "No score yet" ? "default" : badge}>{row.status}</Badge>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function PlacementImpactPreview({
  preview,
  studentName,
  sourceClass,
  destinationClass,
  effectiveDate,
  reassignmentTitle,
}) {
  if (!preview) return null;
  const groups = buildPlacementSubjectGroups(preview);
  const subjects = [
    ...(preview.subjects_remaining_applicable || []),
    ...(preview.subjects_becoming_historical_only || []),
    ...(preview.destination_subjects_without_scores || []),
  ];
  const subjectNames = new Map(subjects.map((subject) => [subject.curriculum_subject_id, subject.subject_name]));
  const resultImpacts = preview.result_impacts || [];
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2 text-sm font-medium text-text-soft">
        <BookOpen className="h-4 w-4 text-primary" aria-hidden="true" />
        {reassignmentTitle}
      </div>
      <PlacementPath {...{ studentName, sourceClass, destinationClass, effectiveDate }} />
      {groups.length ? (
        <div className="space-y-3">
          {groups.map((group) => <SubjectGroup key={group.id} {...{ group, sourceClass, destinationClass }} />)}
        </div>
      ) : (
        <p className="rounded-xl border border-border p-3 text-sm text-text-muted">No subject changes were returned for this placement.</p>
      )}
      <section className="rounded-xl border border-border bg-surface-muted/25 p-3 sm:p-4">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-text">
          <Info className="h-4 w-4 shrink-0 text-primary" aria-hidden="true" /> Academic impact
        </h3>
        <dl className="mt-3 grid gap-3 text-sm sm:grid-cols-2">
          <div>
            <dt className="text-xs text-text-muted">Department / specialization</dt>
            <dd className="mt-1 break-words text-text-soft">{preview.current_department || "None"} → {preview.destination_department || "None"}</dd>
          </div>
          <div>
            <dt className="text-xs text-text-muted">Ranking context</dt>
            <dd className="mt-1 text-text-soft">{preview.ranking_context_affected ? "Affected; replacement reporting may be required" : "Unchanged"}</dd>
          </div>
        </dl>
        {(preview.teacher_comment_requires_review || preview.report_card_affected) && (
          <div className="mt-3 flex flex-wrap gap-2">
            {preview.teacher_comment_requires_review && <Badge variant="warning">Teacher comment needs review</Badge>}
            {preview.report_card_affected && <Badge variant="warning">Report card affected</Badge>}
          </div>
        )}
        {preview.warnings?.length > 0 && (
          <ul className="mt-3 list-disc space-y-1 pl-5 text-sm text-text-soft">
            {preview.warnings.map((warning) => <li key={warning}>{warning}</li>)}
          </ul>
        )}
        <p className="mt-3 text-xs leading-relaxed text-text-muted">
          Original CBT/TMA attempts and assessment scores remain intact. Compatible draft results
          follow same-level class reassignment; finalized results require explicit authorization.
          Subjects not offered by the destination remain historical.
        </p>
      </section>
      {resultImpacts.length > 0 && (
        <details className="rounded-xl border border-border p-3 text-sm">
          <summary className="cursor-pointer font-semibold text-text">Academic result continuity ({resultImpacts.length})</summary>
          <ul className="mt-3 divide-y divide-border/70">
            {resultImpacts.map((item) => (
              <li key={item.result_id} className="space-y-1 py-2">
                <p className="break-words font-medium text-text">{subjectNames.get(item.curriculum_subject_id) || item.curriculum_subject_id}</p>
                <p className="text-text-soft">{item.status.toUpperCase()} · {resultImpactLabel(item.action)}</p>
                {item.reason && <p className="text-xs text-text-muted">{item.reason}</p>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
