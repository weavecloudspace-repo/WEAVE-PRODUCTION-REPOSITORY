import { api } from "./api";
import { tmaReadRequest } from "./tmaReadRequest";

const path = (id, suffix = "") => `/tma/assignments/${id}${suffix}`;
const read = (endpoint, options = {}) =>
  tmaReadRequest((signal) => api.get(endpoint, { signal }), options);
export const tmaService = {
  configuration: () => read("/tma/configuration"),
  terms: () => read("/tma/terms"),
  recordedMarks: (params, options = {}) =>
    tmaReadRequest(
      (signal) => api.get(`/tma/recorded-marks?${new URLSearchParams(params)}`, { signal }),
      options,
    ),
  list: (offset = 0, termId = null, filters = {}, options = {}) => {
    const params = new URLSearchParams({ offset: String(offset), limit: "24" });
    if (termId) params.set("academic_term_id", termId);
    if (filters.search?.trim()) params.set("search", filters.search.trim());
    if (filters.status) params.set("status", filters.status);
    if (filters.needs_attention) params.set("needs_attention", "true");
    if (filters.academic_level_id) params.set("academic_level_id", filters.academic_level_id);
    return read(`/tma/assignments?${params.toString()}`, options);
  },
  create: (body) => api.post("/tma/assignments", body),
  get: (id) => read(path(id)),
  update: (id, body) => api.patch(path(id), body),
  deleteDraft: (id) => api.delete(path(id)),
  questions: (id) => read(path(id, "/questions")),
  addQuestion: (id, body) => api.post(path(id, "/questions"), body),
  updateQuestion: (id, question, body) =>
    api.patch(path(id, `/questions/${question}`), body),
  deleteQuestion: (id, question) =>
    api.delete(path(id, `/questions/${question}`)),
  readiness: (id) => read(path(id, "/readiness")),
  activate: (id) => api.post(path(id, "/activate"), {}),
  reopen: (id, closesAt) => api.post(path(id, "/reopen"), { closes_at: closesAt }),
  close: (id) => api.post(path(id, "/close"), {}),
  cancel: (id, reason) => api.post(path(id, "/cancel"), { reason }),
  cancellation: (id) => read(path(id, "/cancellation")),
  cancellationConflicts: (id) => read(path(id, "/cancellation/conflicts")),
  zeroConflicts: (id) => read(path(id, "/deadline-zeros/conflicts")),
  exemptZero: (id, studentId, reason) =>
    api.post(path(id, `/deadline-zeros/exempt/${studentId}`), { reason }),
  retryCancellation: (id) => api.post(path(id, "/cancellation/retry"), {}),
  revise: (id) => api.post(path(id, "/revisions"), {}),
  revisions: (id) => read(path(id, "/revisions")),
  submissions: (id, params, options = {}) =>
    read(path(id, `/submissions?${new URLSearchParams(params)}`), options),
  images: (id) => read(path(id, "/images")),
  uploadImage: (id, file) => {
    const body = new FormData();
    body.append("file", file);
    return api.postForm(path(id, "/images"), body);
  },
  imageUrl: (id, asset) => read(path(id, `/images/${asset}/url`)),
  deleteImage: (id, asset) => api.delete(path(id, `/images/${asset}`)),
  generate: (id, body, key) =>
    api.post(path(id, "/ai/questions/generate"), body, {
      headers: { "Idempotency-Key": key },
    }),
  regenerate: (id, body, key) =>
    api.post(path(id, "/ai/questions/regenerate"), body, {
      headers: { "Idempotency-Key": key },
    }),
  importQuestion: (id, question) =>
    api.post(path(id, "/ai/questions/import"), { question }),
  importQuestions: (id, body) => api.post(path(id, "/ai/questions/import-bulk"), body),
};
