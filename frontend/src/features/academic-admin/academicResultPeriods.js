const PAGE_SIZE = 100;

async function allPages(list, filters = {}) {
  const rows = [];
  for (let skip = 0; ; skip += PAGE_SIZE) {
    const response = await list({ ...filters, skip, limit: PAGE_SIZE });
    const page = Array.isArray(response) ? response : (response?.items ?? []);
    rows.push(...page);
    if (page.length < PAGE_SIZE || rows.length >= response?.total) return rows;
  }
}

export async function loadAcademicResultPeriods(service) {
  // The standard term list deliberately excludes closed terms for setup workflows.
  // Academic records need both lists without changing that default for other callers.
  const [sessions, availableTerms, closedTerms] = await Promise.all([
    allPages(service.listSessions),
    allPages(service.listTerms),
    allPages(service.listTerms, { status: "closed" }),
  ]);
  const terms = [...new Map([...closedTerms, ...availableTerms].map((term) => [term.id, term])).values()];
  terms.sort((a, b) =>
    Number(Boolean(b.is_current)) - Number(Boolean(a.is_current)) ||
    (b.start_date ?? "").localeCompare(a.start_date ?? ""),
  );
  return { sessions, terms };
}

export function termsForSession(terms, sessionId) {
  return terms.filter((term) => term.academic_session_id === sessionId);
}

export function termForSession(terms, sessionId, preferredTermId) {
  const choices = termsForSession(terms, sessionId);
  return choices.find((term) => term.id === preferredTermId) ||
    choices.find((term) => term.is_current) ||
    choices[0] ||
    null;
}

export function resolveAcademicResultPeriod(sessions, terms, selection = {}) {
  const session = sessions.find((item) => item.id === selection.academic_session_id) ||
    sessions.find((item) => item.is_current) ||
    sessions[0] ||
    null;
  return {
    session,
    term: termForSession(terms, session?.id, selection.academic_term_id),
  };
}
