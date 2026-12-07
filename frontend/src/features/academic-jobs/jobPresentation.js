// Keep the initial acknowledgement readable, without slowing requests or the worker.
export const MIN_JOB_PRESENTATION_MS = 1400;
const recent = new Map();
const terminal = new Set(["completed", "partially_completed", "failed", "cancelled"]);

export function rememberJobAcknowledgement(id, now = performance.now()) {
  if (!id) return;
  for (const [key, until] of recent) {
    if (until <= now) recent.delete(key);
  }
  recent.set(id, now + MIN_JOB_PRESENTATION_MS);
}

const terminalIds = (jobs) => jobs.filter((job) => terminal.has(job?.status)).map(({ id }) => id);

function remainingAcknowledgements(ids, now) {
  return ids.reduce((ms, id) => Math.max(ms, (recent.get(id) ?? now) - now), 0);
}

export function remainingJobPresentation(jobs, now = performance.now()) {
  return remainingAcknowledgements(terminalIds(jobs), now);
}

export function waitForJobPresentation(jobs, signal) {
  return waitForJobAcknowledgements(terminalIds(jobs), signal);
}

export function waitForJobAcknowledgements(ids, signal) {
  const delay = remainingAcknowledgements(ids, performance.now());
  if (!delay || signal?.aborted) return undefined;
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, delay);
    signal?.addEventListener("abort", finish, { once: true });
  });
}
