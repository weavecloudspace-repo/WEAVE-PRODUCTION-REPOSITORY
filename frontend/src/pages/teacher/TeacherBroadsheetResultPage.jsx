import { useAcademicRealtime } from "../../hooks/useAcademicRealtime";
import { useAcademicRequestQueue } from "../../hooks/useAcademicRequestQueue";
import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router-dom";

import Modal from "../../components/ui/Modal";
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

function BroadsheetResultContent({ role, studentId, classId, sessionId, termId, startup = false }) {
  const requestKey = JSON.stringify([role, studentId, classId, sessionId, termId]);
  const [loaded, setLoaded] = useState(null);
  const result = loaded?.key === requestKey ? loaded.value : null;
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const previousKey = useRef(null);
  const loadResult = useAcademicRequestQueue(requestKey, async ({ controller, quiet }) => {
    const changed = previousKey.current !== requestKey;
    previousKey.current = requestKey;
    if (changed) {
      setLoaded(null);
      setError("");
    }
    if (!studentId || !classId || !sessionId || !termId) {
      setError("Select a class, session, and term on the broadsheet to view a student’s result.");
      setLoading(false);
      return;
    }
    if (changed) setLoading(true);
    const load = role === "admin"
      ? reportCommentService.getAdminBroadsheetStudent
      : reportCommentService.getTeacherBroadsheetStudent;
    await load(
      studentId,
      { class_id: classId, academic_session_id: sessionId, academic_term_id: termId },
      { signal: controller.signal },
    )
      .then((response) => {
        if (!controller.signal.aborted) { setLoaded({ key: requestKey, value: response }); setError(""); }
      })
      .catch((requestError) => {
        if (!controller.signal.aborted && (!quiet || [401, 403, 404].includes(requestError?.response?.status ?? requestError?.status))) {
          setError(parseApiError(requestError, "Could not load this student’s result.").message);
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
  });
  useEffect(() => { void loadResult(); }, [loadResult]);
  useAcademicRealtime({ enabled: Boolean(studentId && classId && termId), domains: ["broadsheet", "results"], classId: role === "admin" ? undefined : classId, termId, studentId },
    () => void loadResult({ quiet: true }));

  return (
      <div className="mx-auto w-full min-w-0 max-w-5xl space-y-5">
        {loading ? <LoadingState label="Loading student result..." startup={startup} /> : null}
        {error ? <div role="alert" className="rounded-xl border border-error/30 bg-error-soft p-4 text-error">{error}</div> : null}
        {result && !loading && !error ? (
          <>
            <header className="flex min-w-0 items-center gap-4 rounded-xl border border-border bg-surface p-4 sm:gap-5 sm:p-5">
              <BroadsheetStudentPortrait
                role={role}
                url={result.passport_photo_url}
                studentId={studentId}
                classId={classId}
                sessionId={sessionId}
                termId={termId}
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
  );
}

export function BroadsheetResultDrawer({ role, studentId, classId, sessionId, termId, onClose }) {
  return (
    <Modal
      open={Boolean(studentId)}
      title="Student result"
      placement="right"
      className="sm:!max-w-[52rem]"
      onClose={onClose}
    >
      {studentId ? <BroadsheetResultContent {...{ role, studentId, classId, sessionId, termId }} /> : null}
    </Modal>
  );
}

export default function TeacherBroadsheetResultPage() {
  const { studentId } = useParams();
  const [searchParams] = useSearchParams();
  const { state } = useLocation();
  const returnQuery = searchParams.toString();
  const back = useMemo(() => (
    <PageBackAction to={`/teacher/student-comments${returnQuery ? `?${returnQuery}` : ""}`} state={state}>
      Back to Broadsheet
    </PageBackAction>
  ), [returnQuery, state]);

  return (
    <DashboardLayout role="teacher" title="Student Result" actions={back}>
      <BroadsheetResultContent
        startup
        role="teacher" studentId={studentId} classId={searchParams.get("class_id")}
        sessionId={searchParams.get("academic_session_id")} termId={searchParams.get("academic_term_id")}
      />
    </DashboardLayout>
  );
}
