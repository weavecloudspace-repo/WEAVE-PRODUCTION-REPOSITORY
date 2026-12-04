import { ArrowLeft } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import EmptyState from "../../components/shared/EmptyState";
import LoadingState from "../../components/shared/LoadingState";
import Card from "../../components/ui/Card";
import { parseApiError } from "../../services/api";
import { reportCommentService } from "../../services/reportCommentService";

const termLabels = { first_term: "First term", second_term: "Second term", third_term: "Third term" };

export default function TeacherBroadsheetResultPage() {
  const { studentId } = useParams();
  const [searchParams] = useSearchParams();
  const { state } = useLocation();
  const classId = searchParams.get("class_id");
  const sessionId = searchParams.get("academic_session_id");
  const termId = searchParams.get("academic_term_id");
  const requestKey = JSON.stringify([studentId, classId, sessionId, termId]);
  const [loaded, setLoaded] = useState(null);
  const result = loaded?.key === requestKey ? loaded.value : null;
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoaded(null);
    setError("");
    if (!studentId || !classId || !sessionId || !termId) {
      setError("Select a class, session, and term on the broadsheet to view a student’s result.");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    reportCommentService.getTeacherBroadsheetStudent(
      studentId,
      { class_id: classId, academic_session_id: sessionId, academic_term_id: termId },
      { signal: controller.signal },
    )
      .then((response) => {
        if (!controller.signal.aborted) setLoaded({ key: requestKey, value: response });
      })
      .catch((requestError) => {
        if (!controller.signal.aborted) {
          setError(parseApiError(requestError, "Could not load this student’s result.").message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [studentId, classId, sessionId, termId, requestKey]);

  return (
    <DashboardLayout role="teacher" title="Student Result">
      <div className="mx-auto max-w-5xl space-y-5">
        <Link
          to={`/teacher/student-comments?${searchParams.toString()}`}
          state={state}
          className="inline-flex min-h-11 items-center gap-2 font-semibold text-primary"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Back to Broadsheet
        </Link>
        {loading ? <LoadingState label="Loading student result..." /> : null}
        {error ? <div role="alert" className="rounded-xl border border-error/30 bg-error-soft p-4 text-error">{error}</div> : null}
        {result && !loading && !error ? (
          <>
            <header>
              <p className="text-sm font-medium text-text-muted">Student result</p>
              <h1 className="mt-1 text-2xl font-semibold text-text">{result.student_name}</h1>
              <p className="mt-1 text-sm text-text-muted">
                {[result.admission_number, result.class_name, result.academic_session_name,
                  termLabels[result.academic_term_name] || result.academic_term_name].filter(Boolean).join(" · ")}
              </p>
              <p className="mt-2 text-sm text-text-muted">Only locked marks are shown. This is not a published report card.</p>
            </header>
            {!result.results.length ? (
              <Card className="p-6">
                <EmptyState title="No locked results yet" description="Subject marks will appear here after results are locked." />
              </Card>
            ) : (
              <div className="grid items-start gap-4 md:grid-cols-2">
                {result.results.map((subject) => (
                  <Card key={subject.result_id} className="p-4 sm:p-5">
                    <div className="flex items-start justify-between gap-3">
                      <h2 className="break-words text-base font-semibold text-text">{subject.subject_name}</h2>
                      <p className="shrink-0 text-right font-semibold tabular-nums text-text">
                        Total: {subject.score}{subject.grade ? <span className="ml-2 text-sm text-text-muted">({subject.grade})</span> : null}
                      </p>
                    </div>
                    {subject.components.length ? (
                      <dl className="mt-3 divide-y divide-border border-t border-border text-sm">
                        {subject.components.map((component) => (
                          <div key={component.name} className="flex justify-between gap-3 py-2">
                            <dt className="text-text-soft">{component.name}</dt>
                            <dd className="shrink-0 tabular-nums text-text">{component.score} / {component.maximum_score}</dd>
                          </div>
                        ))}
                      </dl>
                    ) : null}
                  </Card>
                ))}
              </div>
            )}
          </>
        ) : null}
      </div>
    </DashboardLayout>
  );
}
