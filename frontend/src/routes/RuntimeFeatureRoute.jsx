import LoadingState from "../components/shared/LoadingState";
import DashboardStartupNavigate from "../components/layout/DashboardStartupNavigate";
import { useRuntimeFeatureConfig } from "../hooks/useRuntimeConfig";

const fallbackDashboardByRole = {
  admin: "/admin/dashboard",
  teacher: "/teacher/dashboard",
  student: "/student/dashboard",
  parent: "/parent/dashboard",
  superadmin: "/superadmin/dashboard",
};

function RuntimeFeatureRoute({ feature, role, children }) {
  const { config, readiness, retry } = useRuntimeFeatureConfig();
  if (readiness === "idle" || readiness === "loading") {
    return <LoadingState label="Checking feature availability..." startup />;
  }
  if (readiness === "error") {
    return (
      <section role="alert" className="mx-auto max-w-lg rounded-xl border border-error/30 bg-error-soft p-5">
        <p>We couldn't check whether this feature is available.</p>
        <button type="button" className="mt-3 font-semibold text-primary underline" onClick={retry}>
          Try again
        </button>
      </section>
    );
  }
  if (config?.features?.[feature] === false) {
    return <DashboardStartupNavigate to={fallbackDashboardByRole[role] || "/"} replace />;
  }
  return children;
}

export default RuntimeFeatureRoute;
