import assert from "node:assert/strict";
import test from "node:test";
import {
  loadAcademicResultPeriods,
  resolveAcademicResultPeriod,
  termForSession,
  termsForSession,
} from "./academicResultPeriods.js";

const sessions = [{ id: "current", is_current: true }, { id: "past" }, { id: "empty" }];
const open = { id: "current-2", academic_session_id: "current", is_current: true, start_date: "2026-01-01" };
const closed = [
  { id: "current-1", academic_session_id: "current", start_date: "2025-09-01" },
  { id: "past-2", academic_session_id: "past", start_date: "2025-01-01" },
  { id: "past-1", academic_session_id: "past", start_date: "2024-09-01" },
];
const allTerms = [open, ...closed];

test("includes closed terms and reads every page without changing the ordinary term list", async () => {
  const oldSessions = Array.from({ length: 100 }, (_, i) => ({ id: `old-${i}` }));
  const oldTerms = oldSessions.map(({ id }) => ({ id: `term-${id}`, academic_session_id: id, start_date: "2024-01-01" }));
  const calls = [];
  const paginate = (rows, { skip, limit }) => ({ items: rows.slice(skip, skip + limit), total: rows.length });
  const periods = await loadAcademicResultPeriods({
    listSessions: async (params) => paginate([...sessions, ...oldSessions], params),
    listTerms: async (params) => {
      calls.push(params);
      return paginate(params.status === "closed" ? [...oldTerms, ...closed] : [open], params);
    },
  });

  assert.equal(periods.sessions.length, 103);
  assert.equal(periods.terms.length, 104);
  assert.ok(calls.some(({ status, skip }) => status === "closed" && skip === 100));
  assert.deepEqual(termsForSession(periods.terms, "current"), [open, closed[0]]);
  assert.deepEqual(termsForSession(periods.terms, "past"), closed.slice(1));
});

test("defaults to the current session and current term even when older records come first", () => {
  assert.deepEqual(resolveAcademicResultPeriod(
    [sessions[1], sessions[0]],
    [closed[0], open],
  ), { session: sessions[0], term: open });
});

test("preserves a valid historical selection and never pairs a term with the wrong session", () => {
  const select = (session, term) => resolveAcademicResultPeriod(sessions, allTerms, {
    academic_session_id: session, academic_term_id: term,
  });
  assert.deepEqual(select("current", "current-1"), { session: sessions[0], term: closed[0] });
  assert.deepEqual(select("past", "past-1"), { session: sessions[1], term: closed[2] });
  assert.deepEqual(select("past", "current-2"), { session: sessions[1], term: closed[1] });
  assert.deepEqual(select("empty", "past-1"), { session: sessions[2], term: null });
  assert.equal(termForSession(allTerms, "current"), open);
});
