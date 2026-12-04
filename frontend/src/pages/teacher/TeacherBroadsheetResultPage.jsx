import { useEffect, useMemo, useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import AssessmentResultTable from "../../components/shared/AssessmentResultTable";
import EmptyState from "../../components/shared/EmptyState";
import PageBackAction from "../../components/shared/PageBackAction";
import LoadingState from "../../components/shared/LoadingState";
import Card from "../../components/ui/Card";
import { parseApiError } from "../../services/api";
import { reportCommentService } from "../../services/reportCommentService";

import BroadsheetStudentPortrait from "./BroadsheetStudentPortrait";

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

  const returnQuery = searchParams.toString();
  const back = useMemo(() => (
    <PageBackAction
      to={`/teacher/student-comments${returnQuery ? `?${returnQuery}` : ""}`}
      state={state}
    >
      Back to Broadsheet
    </PageBackAction>
  ), [returnQuery, state]);

  return (
    <DashboardLayout role="teacher" title="Student Result" actions={back}>
      <div className="mx-auto w-full min-w-0 max-w-5xl space-y-5">
        {loading ? <LoadingState label="Loading student result..." /> : null}
        {error ? <div role="alert" className="rounded-xl border border-error/30 bg-error-soft p-4 text-error">{error}</div> : null}
        {result && !loading && !error ? (
          <>
            <header className="flex min-w-0 items-center gap-4 rounded-xl border border-border bg-surface p-4 sm:gap-5 sm:p-5">
              <BroadsheetStudentPortrait
                url={result.passport_photo_url}
                studentId={studentId}
                classId={classId}
                sessionId={sessionId}
                termId={termId}
                large
              />
              <div className="min-w-0">
                <h2 className="break-words text-xl font-semibold text-text sm:text-2xl">{result.student_name}</h2>
                <p className="mt-1 break-words text-sm text-text-muted">
                  {[result.admission_number, result.class_name, result.academic_session_name,
                    termLabels[result.academic_term_name] || result.academic_term_name].filter(Boolean).join(" · ")}
                </p>
                <p className="mt-2 text-xs text-text-muted sm:text-sm">Only locked marks are shown. This is not a published report card.</p>
              </div>
            </header>
            {!result.results.length ? (
              <Card className="p-6">
                <EmptyState title="No locked results yet" description="Subject marks will appear here after results are locked." />
              </Card>
            ) : (
              <Card className="min-w-0 overflow-hidden">
                <AssessmentResultTable
                  lines={result.results}
                  caption="Locked subject results by assessment"
                  trailingColumns={[
                    { label: "Total", render: (line) => line.score ?? "—" },
                    { label: "Grade", render: (line) => line.grade || "—" },
                  ]}
                />
              </Card>
            )}
          </>
        ) : null}
      </div>
    </DashboardLayout>
  );
}
