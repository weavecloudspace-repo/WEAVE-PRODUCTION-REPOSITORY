// Header registration is scoped to a route, not cleared by a parent effect.
// A child may register before its shell's mount effects (including on login).
export function getDashboardPageMeta(registration, scope, role, onboardingModalEnabled) {
  if (registration?.scope === scope) return registration.meta;
  return {
    role,
    title: null,
    description: null,
    actions: null,
    onboardingModalEnabled,
  };
}

export function registerDashboardPageMeta(current, scope, meta, role, onboardingModalEnabled) {
  const next = {
    role: meta.role || role,
    title: meta.title || null,
    description: meta.description || null,
    actions: meta.actions || null,
    onboardingModalEnabled: meta.onboardingModalEnabled ?? onboardingModalEnabled,
  };

  if (
    current?.scope === scope &&
    current.meta.role === next.role &&
    current.meta.title === next.title &&
    current.meta.description === next.description &&
    current.meta.actions === next.actions &&
    current.meta.onboardingModalEnabled === next.onboardingModalEnabled
  ) {
    return current;
  }
  return { scope, meta: next };
}
