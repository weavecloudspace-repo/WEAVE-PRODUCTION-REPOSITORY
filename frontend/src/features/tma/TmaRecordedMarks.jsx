import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Button from "../../components/ui/Button";
import { getErrorMessage } from "../../services/api";
import { tmaService } from "../../services/tmaService";
import { recordedMarkResultHref } from "./recordedMarkResultHref.js";

const PAGE_SIZE = 25;

function RecordedMarksList({ academicSessionId, academicTermId, componentId }) {
  const [page, setPage] = useState(0);
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    tmaService.recordedMarks({
      academic_session_id: academicSessionId,
      academic_term_id: academicTermId,
      assessment_component_id: componentId,
      skip: page * PAGE_SIZE,
      limit: PAGE_SIZE,
    }, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setResult(data);
    }).catch((requestError) => {
      if (!controller.signal.aborted) {
        setError(getErrorMessage(requestError, "Could not load recorded marks."));
      }
    });
    return () => controller.abort();
  }, [academicSessionId, academicTermId, componentId, page, reload]);

  const go = (nextPage) => {
    setResult(null);
    setError("");
    setPage(nextPage);
  };
  const items = result?.items || [];
  if (error) return (
    <div className="space-y-2">
      <p role="alert" className="text-sm text-error">{error}</p>
      <Button type="button" variant="outline" size="small" onClick={() => {
        setError("");
        setReload((value) => value + 1);
      }}>Try again</Button>
    </div>
  );
  if (!result) return <p role="status" className="text-sm text-text-muted">Loading recorded marks…</p>;
  if (!items.length && page === 0) return <p className="text-sm text-text-muted">No recorded marks remain. Try saving the assignment again.</p>;

  return (
    <div className="space-y-3">
      <p className="text-xs text-text-muted">Review only marks entered in error. Clearing a genuine mark is not required; choose another component instead.</p>
      <ul className="max-h-64 divide-y divide-border overflow-y-auto rounded-lg border border-border">
        {items.map((item) => (
          <li key={item.score_id} className="space-y-1 p-3 text-sm">
            <p className="font-semibold">{item.student_name}</p>
            <p className="text-text-muted">{item.class_name} · {item.subject_name} · {item.score}/{item.maximum_score}</p>
            <p className="text-xs text-text-muted">{item.is_tma_owned ? "Graded by TMA" : "Not graded by TMA"} · {item.status}</p>
            <Link
              className="text-sm font-semibold text-primary underline"
              to={recordedMarkResultHref(item, academicSessionId, academicTermId)}
              target="_blank"
              rel="noopener noreferrer"
            >Open Results for {item.student_name} (new tab)</Link>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-text-muted">{result.total} recorded marks</p>
        <div className="flex gap-2">
          <Button type="button" size="small" variant="outline" disabled={page === 0} onClick={() => go(page - 1)}>Previous</Button>
          <Button type="button" size="small" variant="outline" disabled={(page + 1) * PAGE_SIZE >= result.total} onClick={() => go(page + 1)}>Next</Button>
        </div>
      </div>
    </div>
  );
}

export default function TmaRecordedMarks({ context, isAdmin }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <aside className="space-y-3 rounded-xl border border-warning/30 bg-warning-soft p-3">
      <p role="alert" className="text-sm font-medium text-warning">{context.message}</p>
      {isAdmin && (
        <>
          <Button type="button" size="small" variant="outline" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "Hide recorded marks" : "View recorded marks"}
          </Button>
          {expanded && (
            <RecordedMarksList
              academicSessionId={context.academic_session_id}
              academicTermId={context.academic_term_id}
              componentId={context.assessment_component_id}
            />
          )}
        </>
      )}
    </aside>
  );
}
