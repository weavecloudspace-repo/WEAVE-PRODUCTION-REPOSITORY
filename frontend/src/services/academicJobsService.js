import { rememberJobAcknowledgement } from "../features/academic-jobs/jobPresentation";
import { api, authSession } from "./api";

const ROOT = "/tenant-admin/academic/jobs";
const TEACHER_ROOT = "/teachers/me/student-comments/jobs";
const inFlight = new Map();
export const ACADEMIC_JOBS_CHANGED = "weave:academic-jobs-changed";
export const TEACHER_COMMENT_JOB_FINISHED = "weave:teacher-comment-job-finished";

function announce(job) {
  if (["queued", "running"].includes(job?.status)) rememberJobAcknowledgement(job.id);
  window.dispatchEvent(new CustomEvent(ACADEMIC_JOBS_CHANGED, { detail: job }));
  return job;
}

async function requestIdentity(kind, payload) {
  const user = authSession.getUser() || {};
  const input = new TextEncoder().encode(JSON.stringify([user.tenant_id, user.id, kind, payload]));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", input));
  const key = "weave:academic-job:" + Array.from(digest, (byte) => byte.toString(16).padStart(2, "0")).join("");
  const now = Date.now();
  let id = crypto.randomUUID();
  try {
    const previous = JSON.parse(window.sessionStorage.getItem(key) || "null");
    if (previous?.id && previous.expires > now) id = previous.id;
    window.sessionStorage.setItem(key, JSON.stringify({ id, expires: now + 15 * 60 * 1000 }));
  } catch {
    // Storage can be unavailable in a private or restricted browser.
  }
  return { key, id };
}

const jobService = (root) => ({
  list: ({ category, active, class_id, academic_session_id, academic_term_id, status, limit = 25, offset = 0, signal } = {}) => {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (category) params.set("category", category);
    if (active) params.set("active", "true");
    for (const [name, value] of Object.entries({ class_id, academic_session_id, academic_term_id, status })) {
      if (value) params.set(name, value);
    }
    return api.get(`${root}?${params}`, { signal });
  },

  detail: (id, { signal, offset = 0, limit = 100, outcomeStatus } = {}) => {
    const params = new URLSearchParams({ offset: String(offset), limit: String(limit) });
    if (outcomeStatus) params.set("outcome_status", outcomeStatus);
    return api.get(`${root}/${encodeURIComponent(id)}?${params}`, { signal });
  },

  enqueue: async (kind, payload) => {
    const { key, id } = await requestIdentity(kind, payload);
    if (inFlight.has(key)) return inFlight.get(key);
    const request = api.post(root, { request_id: id, kind, payload }).then((result) => {
      try {
        window.sessionStorage.removeItem(key);
      } catch {
        // The job is already durable on the server.
      }
      return announce(result);
    }).finally(() => inFlight.delete(key));
    inFlight.set(key, request);
    return request;
  },

  clearCompletedHistory: (category) => api.delete(
    `${root}/history${category ? `?${new URLSearchParams({ category })}` : ""}`,
  ),

  retry: async (id) => announce(await api.post(`${root}/${encodeURIComponent(id)}/retry`)),
  cancel: async (id) => announce(await api.post(`${root}/${encodeURIComponent(id)}/cancel`)),
});

export const academicJobsService = jobService(ROOT);
export const teacherCommentJobsService = {
  ...jobService(TEACHER_ROOT),
  capability: () => api.get(`${TEACHER_ROOT}/capability`),
};
