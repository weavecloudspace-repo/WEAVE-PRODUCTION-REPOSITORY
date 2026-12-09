const includesScope = (ids, value) => !value || !Array.isArray(ids) || !ids.length || ids.includes(value);

export function matchesAcademicChange(data, { domains, classId, termId, studentId }) {
  return Array.isArray(data?.domains) && data.domains.some((domain) => domains.includes(domain))
    && includesScope(data.class_ids, classId)
    && includesScope(data.term_ids, termId)
    && includesScope(data.student_ids, studentId);
}

export function isOwnAcademicChange(data, requestIds) {
  return data?.roster_changed === false && Boolean(data.origin_request_id)
    && requestIds.has(data.origin_request_id);
}

export function createAcademicEventDeduper(maximum = 100) {
  const seen = new Set();
  return (id) => {
    if (!id) return false;
    if (seen.has(id)) return true;
    seen.add(id);
    if (seen.size > maximum) seen.delete(seen.values().next().value);
    return false;
  };
}

export function createAcademicRefreshScheduler({ refresh, visible, setTimer, clearTimer, delay = 180 }) {
  let pending = false;
  let timer;
  let stopped = false;
  const flush = () => {
    if (stopped || !pending || timer != null || !visible()) return;
    timer = setTimer(() => {
      timer = undefined;
      if (stopped || !visible()) return;
      pending = false;
      refresh();
    }, delay);
  };
  return {
    flush,
    schedule() {
      pending = true;
      flush();
    },
    stop() {
      stopped = true;
      if (timer != null) clearTimer(timer);
    },
  };
}
