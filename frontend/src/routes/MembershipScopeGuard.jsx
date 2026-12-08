import { Outlet, useLocation } from "react-router-dom";
import DashboardStartupNavigate from "../components/layout/DashboardStartupNavigate";

import LoadingState from "../components/shared/LoadingState";
import { authSession } from "../services/api";
import { getValidTokenPayload } from "../utils/auth";

const ACCOUNT_ACTOR_TYPES = new Set(["parent_account", "teacher_account"]);

function MembershipScopeGuard({ role }) {
  const location = useLocation();
  const payload = getValidTokenPayload();
  const user = authSession.getUser() || {};
  const normalizedRole = String(role || "").trim().toLowerCase();
  const actorType = String(
    payload?.actor_type || user?.actor_type || ""
  ).trim().toLowerCase();
  const tenantId = payload?.tenant_id || user?.tenant_id || null;
  const expectedActorType = normalizedRole === "parent" ? "parent" : "teacher";

  if (!payload) {
    // The protected parent owns restoration; never enter a scoped workspace
    // or redirect merely because an access token is waiting to be refreshed.
    if (authSession.getToken() || authSession.getUser()) {
      return <LoadingState label="Restoring school access..." startup />;
    }
    return <DashboardStartupNavigate to="/login" replace state={{ from: location }} />;
  }

  if (
    ACCOUNT_ACTOR_TYPES.has(actorType) ||
    actorType !== expectedActorType ||
    !tenantId
  ) {
    return (
      <DashboardStartupNavigate
        to={`/${normalizedRole}/schools`}
        replace
        state={{ from: location }}
      />
    );
  }

  return <Outlet />;
}

export default MembershipScopeGuard;
