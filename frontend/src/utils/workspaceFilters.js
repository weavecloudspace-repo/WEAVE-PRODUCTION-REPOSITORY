const PREFIX = "weave:workspace-filters:v1:";
const MAX_AGE_MS = 8 * 60 * 60 * 1000;

export function workspaceFilterKey(page, claims) {
  const { sub, sid, tenant_id: tenant, role, actor_type: actorType } = claims ?? {};
  if (!sub || !sid || !tenant || !role) return "";
  return PREFIX + JSON.stringify([page, sub, sid, tenant, role, actorType ?? ""]);
}

function stringsOnly(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).filter(([, field]) => typeof field === "string")
    .map(([key, field]) => [key, field.slice(0, 120)]));
}

export function readWorkspaceFilters(storage, key, now = Date.now()) {
  if (!key) return {};
  try {
    const saved = JSON.parse(storage().getItem(key) || "null");
    if (saved && Number.isFinite(saved.expiresAt) && saved.expiresAt > now) {
      return stringsOnly(saved.filters);
    }
  } catch {
    // Blocked storage or an invalid snapshot is equivalent to a clean entry.
  }
  return {};
}

export function saveWorkspaceFilters(storage, key, patch, now = Date.now()) {
  if (!key) return;
  try {
    const filters = { ...readWorkspaceFilters(storage, key, now), ...stringsOnly(patch) };
    storage().setItem(key, JSON.stringify({ filters, expiresAt: now + MAX_AGE_MS }));
  } catch {
    // Filters still work when browser storage is disabled.
  }
}

export function restoreSelection(options, savedId, getId = (item) => item.id) {
  return options.some((item) => getId(item) === savedId) ? savedId : getId(options[0] ?? {});
}

// Explicit links keep their scope. A search belongs to that saved scope, not to
// a different class or period the user opened from elsewhere.
export function readFilterScope(params, saved, fields) {
  const explicit = Object.fromEntries(fields.filter((field) => params.has(field))
    .map((field) => [field, params.get(field)]));
  const differs = Object.entries(explicit).some(([field, value]) => saved[field] !== value);
  return { ...(differs ? {} : saved), ...explicit };
}

// Only structured filters belong in the URL. Update an existing deep link so
// an old scope cannot override the selection the user just made on refresh.
export function replaceFilterScope(params, setParams, fields, patch, { resetPage = false, removeSearch = false } = {}) {
  const next = new URLSearchParams(params);
  if (fields.some((field) => params.has(field))) {
    for (const field of fields) {
      if (!(field in patch)) continue;
      if (patch[field]) next.set(field, patch[field]);
      else next.delete(field);
    }
  }
  if (resetPage) next.delete("page");
  if (removeSearch) next.delete("search");
  if (next.toString() !== params.toString()) {
    setParams(next, { replace: true, preventScrollReset: true });
  }
}
