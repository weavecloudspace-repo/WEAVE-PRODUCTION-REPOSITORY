import { api } from "./api";
import { rememberById, rememberRecord } from "./patchPayload";

const reportCardsById = new Map();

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

export const reportCardService = {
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
  downloadAdminReportCardPdf: (reportCardId, requestOptions) =>
    api.getBlob(`/tenant-admin/academic/report-cards/${reportCardId}/pdf`, {
      ...requestOptions, cache: "no-store",
    }),
  getClassOverview: (params) =>
    api.get(`/tenant-admin/academic/report-cards/overview${queryString(params)}`),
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
  publishReportCard: async (reportCardId) => {
    const response = await api.post(
      `/tenant-admin/academic/report-cards/${reportCardId}/publish`,
    );
    return rememberRecord(reportCardsById, response);
  },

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
  downloadMyReportCardPdf: (reportCardId, requestOptions) =>
    api.getBlob(`/students/me/academic/report-cards/${reportCardId}/pdf`, {
      ...requestOptions, cache: "no-store",
    }),
  listChildReportCards: (studentId, params = {}, requestOptions) =>
    api.get(
      `/parents/me/children/${studentId}/academic/report-cards${queryString(params)}`,
      requestOptions,
    ),
  downloadChildReportCardPdf: (studentId, reportCardId, requestOptions) =>
    api.getBlob(`/parents/me/children/${studentId}/academic/report-cards/${reportCardId}/pdf`, {
      ...requestOptions, cache: "no-store",
    }),
  getChildReportCard: (studentId, reportCardId, requestOptions) =>
    api.get(
      `/parents/me/children/${studentId}/academic/report-cards/${reportCardId}`,
      requestOptions,
    ),
};

export default reportCardService;
