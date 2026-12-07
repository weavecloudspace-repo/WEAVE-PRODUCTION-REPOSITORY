const terminal = new Set(["completed", "partially_completed", "failed", "cancelled"]);
const keyFor = ({ id, kind }) => `${kind === "import" ? "import" : "academic"}:${id}`;

// A batch lasts as long as any observed job is active or its outcome is
// being verified. History and record-level progress do not enter the ring.
export function createJobBatchProgress() {
  const members = new Map();
  const hasPending = () => [...members.values()].some((status) => !terminal.has(status));
  return {
    observe(jobs) {
      if (jobs.some((job) => !members.has(keyFor(job)) || terminal.has(members.get(keyFor(job)))) && !hasPending()) {
        members.clear();
      }
      for (const job of jobs) members.set(keyFor(job), job.status);
    },
    verify(key) {
      if (!members.has(key) && !hasPending()) members.clear();
      if (!members.has(key)) members.set(key, "checking");
    },
    settle(key, status) {
      if (terminal.has(status)) members.set(key, status);
      else if (!terminal.has(members.get(key))) members.delete(key);
    },
    snapshot() {
      let completed = 0;
      let attention = 0;
      for (const status of members.values()) {
        if (status === "completed") completed += 1;
        else if (terminal.has(status)) attention += 1;
      }
      return {
        total: members.size,
        completed,
        attention,
        remaining: members.size - completed - attention,
      };
    },
  };
}

export function jobBatchLabel({ total, completed, attention }) {
  return [`${completed} of ${total} complete`, attention ? `${attention} need attention` : null]
    .filter(Boolean).join(" · ");
}
