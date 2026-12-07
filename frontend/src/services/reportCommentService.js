import { api } from "./api";

const queryString = (params = {}) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      if (Array.isArray(value)) {
        value.forEach((item) => query.append(key, String(item)));
      } else {
        query.set(key, String(value));
      }
    }
  });
  const value = query.toString();
  return value ? `?${value}` : "";
};

export const reportCommentService = {
  getTeacherCommentSummary: (options) => api.get("/teachers/me/student-comments/summary", options),
  getTeacherCommentScope: () => api.get("/teachers/me/student-comments/summary?scope_only=true"),
  listTeacherGradingScales: () => api.get("/teachers/academics/grading-scales"),
  listTeacherTemplates: (params) =>
    api.get(`/teachers/me/comment-templates${queryString(params)}`),
  createTeacherTemplate: (payload) =>
    api.post("/teachers/me/comment-templates", payload),
  updateTeacherTemplate: (templateId, payload) =>
    api.patch(`/teachers/me/comment-templates/${templateId}`, payload),
  deleteTeacherTemplate: (templateId) =>
    api.delete(`/teachers/me/comment-templates/${templateId}`),

  listAdminTemplates: (params) =>
    api.get(`/tenant-admin/academic/comment-templates${queryString(params)}`),
  createAdminTemplate: (payload) =>
    api.post("/tenant-admin/academic/comment-templates", payload),
  updateAdminTemplate: (templateId, payload) =>
    api.patch(`/tenant-admin/academic/comment-templates/${templateId}`, payload),
  deleteAdminTemplate: (templateId) =>
    api.delete(`/tenant-admin/academic/comment-templates/${templateId}`),

  listTeacherStudentComments: (params, options) =>
    api.get(`/teachers/me/student-comments${queryString(params)}`, options),
  getTeacherBroadsheet: (params, options) =>
    api.get(`/teachers/me/student-comments/broadsheet${queryString(params)}`, options),
  getTeacherBroadsheetPassports: (params, options) =>
    api.get(`/teachers/me/student-comments/broadsheet/passports${queryString(params)}`, {
      ...options, cache: "no-store",
    }),
  getTeacherBroadsheetStudent: (studentId, params, options) =>
    api.get(`/teachers/me/student-comments/broadsheet/${encodeURIComponent(studentId)}${queryString(params)}`, options),
  saveTeacherCommentDraft: (studentId, payload) =>
    api.put(`/teachers/me/student-comments/${studentId}/draft`, payload),
  submitTeacherComment: (studentId, payload) =>
    api.post(`/teachers/me/student-comments/${studentId}/submit`, payload),

  listAdminBroadsheet: (params, options) =>
    api.get(`/tenant-admin/academic/report-cards/broadsheet${queryString(params)}`, options),
  getAdminBroadsheetPassports: (params, options) =>
    api.get(`/tenant-admin/academic/report-cards/broadsheet/passports${queryString(params)}`, {
      ...options, cache: "no-store",
    }),
  getAdminBroadsheetStudent: (studentId, params, options) =>
    api.get(`/tenant-admin/academic/report-cards/broadsheet/${encodeURIComponent(studentId)}${queryString(params)}`, options),

  listTeacherCommentOverrides: (params) =>
    api.get(
      `/tenant-admin/academic/report-cards/teacher-comment-overrides${queryString(params)}`,
    ),
  getActiveTeacherCommentOverride: (params, options) =>
    api.get(
      `/tenant-admin/academic/report-cards/teacher-comment-overrides/active${queryString(params)}`,
      { ...options, cache: "no-store" },
    ),
  withdrawTeacherCommentOverride: (overrideId) =>
    api.delete(
      `/tenant-admin/academic/report-cards/teacher-comment-overrides/${encodeURIComponent(overrideId)}`,
    ),
  overrideTeacherComment: (payload) =>
    api.post(
      "/tenant-admin/academic/report-cards/teacher-comment-overrides",
      payload,
    ),
};

export default reportCommentService;
