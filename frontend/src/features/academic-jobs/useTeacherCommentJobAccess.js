import { useEffect, useState, useSyncExternalStore } from "react";
import { useLocation } from "react-router-dom";

import { teacherCommentJobsService } from "../../services/academicJobsService";
import { authSession } from "../../services/api";
import { getCachedDashboardBundle } from "../../services/dashboardSessionCache";

const NO_ACCESS = { can_view: false, enabled: false, submission_enabled: false, loading: false, error: false };

export function useTeacherCommentJobAccess(checkAccess) {
  useSyncExternalStore(authSession.subscribeToken, authSession.getToken);
  const { pathname } = useLocation();
  const user = authSession.getUser();
  const scope = checkAccess && user?.id && user?.tenant_id
    ? `teacher-comment-jobs:${user.tenant_id}:${user.id}`
    : null;
  const [snapshot, setSnapshot] = useState(null);

  useEffect(() => {
    if (!scope) return undefined;
    let active = true;
    const load = () => getCachedDashboardBundle(
      scope,
      teacherCommentJobsService.capability,
      { persist: false, ttlMs: 30000 },
    ).then((access) => {
      if (active) setSnapshot({ scope, access });
    }).catch(() => {
      if (active) setSnapshot({ scope, access: { ...NO_ACCESS, error: true } });
    });
    void load();
    window.addEventListener("focus", load);
    return () => {
      active = false;
      window.removeEventListener("focus", load);
    };
  }, [pathname, scope]);

  if (!scope) return NO_ACCESS;
  if (snapshot?.scope !== scope) return { ...NO_ACCESS, loading: true };
  return {
    can_view: snapshot.access?.can_view === true,
    enabled: snapshot.access?.enabled === true,
    submission_enabled: snapshot.access?.submission_enabled === true,
    error: snapshot.access?.error === true,
    loading: false,
  };
}
