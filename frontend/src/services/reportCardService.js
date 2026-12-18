import { api } from "./api";
import { rememberById, rememberRecord } from "./patchPayload";

const reportCardsById = new Map();
const teacherReportRoot = "/teachers/me/academic/report-cards";

const queryString = (params = {}) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (key === "signal") return;
    if (value !== undefined && value !== null && value !== "") {
      query.set(key, String(value));
    }
  });
  const value = query.toString();
  return value ? `?${value}` : "";
};

const rememberGenerated = (response) => {
  if (Array.isArray(response?.generated)) {
    response.generated.forEach((item) => rememberRecord(reportCardsById, item));
    return response;
  }
  return rememberRecord(reportCardsById, response);
};

const stampRoot = "/tenant-admin/academic/report-cards/school-stamp";

export const reportCardService = {
  getStamp: (signal) => api.get(stampRoot, { cache: "no-store", signal }),
  getStampImage: (asset_id, signal) =>
    api.getBlob(`${stampRoot}/image${queryString({ asset_id })}`, { cache: "no-store", signal }),
  saveStamp: (file, expected) => {
    const body = new FormData();
    body.append("file", file);
    return api.postForm(stampRoot + queryString({ expected }), body);
  },
  toggleStamp: (asset_id, enabled) => api.patch(stampRoot, { asset_id, enabled }),
  removeStamp: (asset_id) => api.delete(stampRoot + queryString({ asset_id })),
  getReportImage: (role, reportCardId, childId, kind, options) => {
    const reportId = encodeURIComponent(reportCardId);
    const requestOptions = { ...options, cache: "no-store" };
    if (role === "admin" || role === "tenant_admin") {
      return api.getBlob(`/tenant-admin/academic/report-cards/${reportId}/media/${kind}`, requestOptions);
    }
    if (role === "teacher") {
      return api.getBlob(`${teacherReportRoot}/${reportId}/media/${kind}`, requestOptions);
    }
    if (role === "student") {
      return api.getBlob(`/students/me/academic/report-cards/${reportId}/media/${kind}`, requestOptions);
    }
    if (role === "parent" && childId) {
      return api.getBlob(`/parents/me/children/${encodeURIComponent(childId)}/academic/report-cards/${reportId}/media/${kind}`, requestOptions);
    }
    return Promise.reject(new Error("Report image is not available."));
  },
  listAdminReportCards: async (params, requestOptions) => {
    const response = await api.get(
      `/tenant-admin/academic/report-cards${queryString(params)}`,
      requestOptions,
    );
    return rememberById(reportCardsById, response);
  },
  getAdminReportCard: async (reportCardId, requestOptions) => {
    const response = await api.get(
      `/tenant-admin/academic/report-cards/${reportCardId}`,
      requestOptions,
    );
    return rememberRecord(reportCardsById, response);
  },
  getClassOverview: (params, requestOptions) =>
    api.get(`/tenant-admin/academic/report-cards/overview${queryString(params)}`, requestOptions),
  generateReportCard: async (payload) => {
    const response = await api.post(
      "/tenant-admin/academic/report-cards/generate",
      payload,
    );
    return rememberGenerated(response);
  },
  regenerateReportCard: async (reportCardId) => {
    const response = await api.post(
      `/tenant-admin/academic/report-cards/${reportCardId}/regenerate`,
    );
    return rememberRecord(reportCardsById, response);
  },
  updatePrincipalComment: async (reportCardId, payload) => {
    const response = await api.patch(
      `/tenant-admin/academic/report-cards/${reportCardId}/principal-comment`,
      payload,
    );
    return rememberRecord(reportCardsById, response);
  },
  publishReportCard: async (reportCardId, rankConfirmation) => {
    const response = await api.post(
      `/tenant-admin/academic/report-cards/${reportCardId}/publish`,
      rankConfirmation ? { rank_confirmation: rankConfirmation } : undefined,
    );
    return rememberRecord(reportCardsById, response);
  },

  getTeacherReportCardFilters: (options) =>
    api.get(`${teacherReportRoot}/filters`, { ...options, cache: "no-store" }),
  listTeacherReportCards: (params, options) =>
    api.get(`${teacherReportRoot}${queryString(params)}`, { ...options, cache: "no-store" }),
  getTeacherReportCard: (id, options) =>
    api.get(`${teacherReportRoot}/${encodeURIComponent(id)}`, { ...options, cache: "no-store" }),
  listMyReportCards: (params = {}, requestOptions) =>
    api.get(
      `/students/me/academic/report-cards${queryString(params)}`,
      requestOptions,
    ),
  getMyReportCard: (reportCardId, requestOptions) =>
    api.get(
      `/students/me/academic/report-cards/${reportCardId}`,
      requestOptions,
    ),
  listChildReportCards: (studentId, params = {}, requestOptions) =>
    api.get(
      `/parents/me/children/${studentId}/academic/report-cards${queryString(params)}`,
      requestOptions,
    ),
  getChildReportCard: (studentId, reportCardId, requestOptions) =>
    api.get(
      `/parents/me/children/${studentId}/academic/report-cards/${reportCardId}`,
      requestOptions,
    ),
};

export default reportCardService;
