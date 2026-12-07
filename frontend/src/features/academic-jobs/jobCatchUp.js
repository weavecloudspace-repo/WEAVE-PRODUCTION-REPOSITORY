import { completionCopy, isJobOutcome } from "./jobCompletion.js";

export function outcomeReceipt({ source, job_id, finished_at } = {}) {
  if (!["academic", "import"].includes(source) || !job_id || !Number.isFinite(Date.parse(finished_at))) return null;
  return { source, job_id, finished_at };
}

export function receiptForJob(job) {
  const isImport = job?.kind === "import";
  return outcomeReceipt({
    source: isImport ? "import" : "academic",
    job_id: job?.id,
    finished_at: isImport ? job.completed_at : job?.finished_at,
  });
}

export function outcomeKey(receipt) {
  if (!receipt) return null;
  const date = new Date(receipt.finished_at).toISOString();
  const fraction = receipt.finished_at.match(/\.(\d+)/)?.[1] || "";
  return JSON.stringify([receipt.source, receipt.job_id, date.slice(0, -1) + fraction.slice(3).replace(/0+$/, "") + "Z"]);
}

export function catchUpItems(items, excluded) {
  const unique = new Map();
  for (const item of Array.isArray(items) ? items : []) {
    const receipt = outcomeReceipt(item);
    const key = outcomeKey(receipt);
    if (!key || excluded.has(key) || unique.has(key) || !item.job) continue;
    const job = { ...item.job, id: receipt.job_id, ...(receipt.source === "import" ? { kind: "import" } : {}) };
    if (isJobOutcome(job)) unique.set(key, { key, job, receipt, copy: completionCopy(job) });
  }
  const priority = ({ job, copy }) => ["failed", "cancelled"].includes(job.status) ? 0 : copy.tone === "warning" ? 1 : 2;
  return [...unique.values()].sort((a, b) =>
    priority(a) - priority(b) || Date.parse(b.receipt.finished_at) - Date.parse(a.receipt.finished_at)).slice(0, 20);
}

export function countsAsNoticeActivity(event, { visible, focused }) {
  return Boolean(event?.isTrusted && visible && focused);
}
