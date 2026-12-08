import { Navigate } from "react-router-dom";

import { useDashboardStartupPending } from "./dashboardStartupContext";

export default function DashboardStartupNavigate(props) {
  useDashboardStartupPending(true);
  return <Navigate {...props} />;
}
