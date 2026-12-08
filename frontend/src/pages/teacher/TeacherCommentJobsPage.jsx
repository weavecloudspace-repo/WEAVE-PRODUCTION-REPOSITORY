import { Link } from "react-router-dom";

import DashboardLayout from "../../components/layout/DashboardLayout";
import LoadingState from "../../components/shared/LoadingState";
import { useTeacherCommentJobAccess } from "../../features/academic-jobs/useTeacherCommentJobAccess";
import AcademicJobsPage from "../admin/AcademicJobsPage";

export default function TeacherCommentJobsPage() {
  const access = useTeacherCommentJobAccess(true);
  if (access.can_view) {
    return (
      <AcademicJobsPage category="teacher-comments" canRetry={({ kind }) =>
        kind === "teacher_comment.submit" ? access.submission_enabled : access.enabled
      } />
    );
  }

  return (
    <DashboardLayout role="teacher" title="Comment Jobs">
      {access.loading ? <LoadingState label="Checking job access…" startup /> : (
        <div className="space-y-3 rounded-xl border border-border bg-surface p-4">
          <p className="text-sm text-text-muted">Comment jobs aren’t available for this account.</p>
          <Link to="/teacher/student-comments" className="text-sm font-semibold text-primary hover:underline">
            Back to Broadsheet
          </Link>
        </div>
      )}
    </DashboardLayout>
  );
}
