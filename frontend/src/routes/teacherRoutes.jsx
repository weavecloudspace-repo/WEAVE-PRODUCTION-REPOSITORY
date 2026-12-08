/* eslint-disable react-refresh/only-export-components */

import { lazy } from "react";
import { Route } from "react-router-dom";

import { DashboardShell } from "../components/layout/DashboardLayout";
import MembershipScopeGuard from "./MembershipScopeGuard";
import RoleGuard from "./RoleGuard";
import RuntimeFeatureRoute from "./RuntimeFeatureRoute";
import TeacherClassDutyRoute from "./TeacherClassDutyRoute";
const TmaPage = lazy(() => import("../features/tma/TmaPage"));
const AIUsagePage = lazy(() => import("../features/ai/AIUsagePage"));
const TmaQuestionPreviewPage = lazy(() => import("../features/tma/TmaQuestionPreviewPage"));
const TmaAIReviewPage = lazy(() => import("../features/tma/TmaAIReviewPage"));

const CommunicationInboxPage = lazy(
  () => import("../pages/shared/CommunicationInboxPage"),
);
const MessagesPage = lazy(() => import("../pages/shared/MessagesPage"));
const NoticeManagementPage = lazy(() => import("../pages/shared/NoticeManagementPage"));
const NoticesPage = lazy(() => import("../pages/shared/NoticesPage"));
const RoleAnalyticsPage = lazy(
  () => import("../pages/shared/RoleAnalyticsPage"),
);
const RoleGettingStartedPage = lazy(
  () => import("../pages/shared/RoleGettingStartedPage"),
);
const RoleSettingsPage = lazy(() => import("../pages/shared/RoleSettingsPage"));
const SchoolCalendarPage = lazy(
  () => import("../pages/shared/SchoolCalendarPage"),
);
const SchoolSwitchPage = lazy(() => import("../pages/shared/SchoolSwitchPage"));
const TeacherAttendancePage = lazy(
  () => import("../pages/teacher/AttendancePage"),
);
const TeacherClassesPage = lazy(() => import("../pages/teacher/MyClassesPage"));
const TeacherCommentTemplatesPage = lazy(
  () => import("../pages/teacher/TeacherCommentTemplatesPage"),
);
const TeacherReportCardsPage = lazy(() => import("../pages/teacher/TeacherReportCardsPage"));
const TeacherResultsPage = lazy(() => import("../pages/teacher/ResultsPage"));
const TeacherStudentsPage = lazy(() => import("../pages/teacher/StudentsPage"));
const TeacherStudentCommentsPage = lazy(
  () => import("../pages/teacher/TeacherStudentCommentsPage"),
);
const TeacherCommentJobsPage = lazy(() => import("../pages/teacher/TeacherCommentJobsPage"));
const TeacherBroadsheetResultPage = lazy(
  () => import("../pages/teacher/TeacherBroadsheetResultPage"),
);
const TeacherSubjectsPage = lazy(() => import("../pages/teacher/SubjectsPage"));
const TeacherDashboardPage = lazy(
  () => import("../pages/teacher/TeacherDashboardPage"),
);

export const teacherRoutes = (
  <Route element={<RoleGuard allowedRoles={["TEACHER"]} />}>
    <Route element={<DashboardShell role="teacher" />}>
      <Route
        path="/teacher/schools"
        element={<SchoolSwitchPage role="teacher" />}
      />
    </Route>
    <Route element={<MembershipScopeGuard role="teacher" />}>
      <Route element={<DashboardShell role="teacher" />}>
        <Route path="/teacher/dashboard" element={<TeacherDashboardPage />} />
        <Route path="/teacher/tma" element={<TmaPage role="teacher" />} />
        <Route path="/teacher/ai-usage" element={<AIUsagePage role="teacher" />} />
        <Route path="/teacher/tma/:assignmentId" element={<TmaPage role="teacher" />} />
        <Route path="/teacher/tma/:assignmentId/questions/:questionId" element={<TmaQuestionPreviewPage role="teacher" />} />
        <Route path="/teacher/tma/:assignmentId/ai-drafts/:draftId" element={<TmaAIReviewPage role="teacher" />} />
        <Route
          path="/teacher/getting-started"
          element={<RoleGettingStartedPage role="teacher" />}
        />
        <Route
          path="/teacher/analytics"
          element={<RoleAnalyticsPage role="teacher" />}
        />
        <Route path="/teacher/students" element={<TeacherStudentsPage />} />
        <Route path="/teacher/subjects" element={<TeacherSubjectsPage />} />
        <Route path="/teacher/results" element={<TeacherResultsPage />} />
        <Route element={<TeacherClassDutyRoute />}>
          <Route path="/teacher/classes" element={<TeacherClassesPage />} />
          <Route path="/teacher/report-cards" element={<TeacherReportCardsPage />} />
          <Route
            path="/teacher/student-comments"
            element={<TeacherStudentCommentsPage />}
          />
          <Route path="/teacher/student-comments/jobs" element={<TeacherCommentJobsPage />} />
          <Route
            path="/teacher/student-comments/:studentId/result"
            element={<TeacherBroadsheetResultPage />}
          />
          <Route
            path="/teacher/comment-templates"
            element={<TeacherCommentTemplatesPage />}
          />
        </Route>
        <Route
          path="/teacher/attendance"
          element={
            <RuntimeFeatureRoute feature="attendance" role="teacher">
              <TeacherAttendancePage />
            </RuntimeFeatureRoute>
          }
        />
        <Route
          path="/teacher/calendar"
          element={<SchoolCalendarPage role="teacher" />}
        />
        <Route path="/teacher/inbox" element={<CommunicationInboxPage />} />
        <Route
          path="/teacher/messages"
          element={
            <RuntimeFeatureRoute feature="messaging" role="teacher">
              <MessagesPage />
            </RuntimeFeatureRoute>
          }
        />
        <Route path="/teacher/notices" element={<NoticeManagementPage mode="teacher" />} />
        <Route path="/teacher/notices/received" element={<NoticesPage />} />
        <Route
          path="/teacher/settings"
          element={<RoleSettingsPage role="teacher" />}
        />
      </Route>
    </Route>
  </Route>
);
