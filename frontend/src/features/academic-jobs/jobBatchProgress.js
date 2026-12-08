const terminal = new Set(["completed", "partially_completed", "failed", "cancelled"]);
const keyFor = ({ id, kind }) => `${kind === "import" ? "import" : "academic"}:${id}`;
const versionOf = (job) => Date.parse(job?.finished_at || job?.completed_at || job?.updated_at || "");

// A batch lasts as long as any observed job is active or its outcome is
// being verified. History and record-level progress do not enter the ring.
export function createJobBatchProgress() {
  const members = new Map();
  const hasPending = () => [...members.values()].some(({ status }) => !terminal.has(status));
  return {
    observe(jobs, { acknowledged = false } = {}) {
      const fresh = jobs.filter((job) => {
        const previous = members.get(keyFor(job));
        // A completion event can arrive before an older active-list request
        // resolves. Only a new acknowledgement or a newer row can reopen it.
        return !terminal.has(previous?.status) || acknowledged || versionOf(job) > previous.version;
      });
      if (fresh.some((job) => !members.has(keyFor(job)) || terminal.has(members.get(keyFor(job)).status)) && !hasPending()) {
        members.clear();
      }
      for (const job of fresh) members.set(keyFor(job), { status: job.status, version: versionOf(job) });
    },
    verify(key) {
      if (!members.has(key) && !hasPending()) members.clear();
      if (!members.has(key)) members.set(key, { status: "checking", version: NaN });
    },
    settle(key, status, outcome) {
      if (terminal.has(status)) members.set(key, { status, version: versionOf(outcome) });
      else if (!terminal.has(members.get(key)?.status)) members.delete(key);
    },
    snapshot() {
      let completed = 0;
      let attention = 0;
      for (const { status } of members.values()) {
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
