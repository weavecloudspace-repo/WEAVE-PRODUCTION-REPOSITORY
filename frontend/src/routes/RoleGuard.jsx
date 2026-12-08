import { Outlet } from "react-router-dom";
import DashboardStartupNavigate from "../components/layout/DashboardStartupNavigate";
import { authSession } from "../services/api";
import { getStoredTokenPayload } from "../utils/auth";

const ROLE_DASHBOARD_ROUTES = {
  admin: "/admin/dashboard",
  teacher: "/teacher/dashboard",
  student: "/student/dashboard",
  parent: "/parent/dashboard",
  superadmin: "/superadmin/dashboard",
};

function RoleGuard({ allowedRoles = [] }) {
  const payload = getStoredTokenPayload();
  const userRole = payload?.role?.toLowerCase();
  const normalizedRoles = allowedRoles.map((role) => role.toLowerCase());

  if (!payload) {
    return <DashboardStartupNavigate to="/login" replace />;
  }

  if (!normalizedRoles.includes(userRole)) {
    const safeRedirect = ROLE_DASHBOARD_ROUTES[userRole];

    if (!safeRedirect) {
      authSession.clear();
      return <DashboardStartupNavigate to="/login" replace />;
    }

    return <DashboardStartupNavigate to={safeRedirect} replace />;
  }

  return <Outlet />;
}

export default RoleGuard;
