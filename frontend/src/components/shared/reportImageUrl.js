import { API_BASE_URL } from "../../services/api.js";
import { resolveReportImageUrl } from "../../utils/reportCardImages.js";

export function reportImageUrl(value) {
  const browserOrigin = globalThis.location?.origin;
  let mediaOrigin = browserOrigin;
  try { mediaOrigin = new URL(API_BASE_URL, browserOrigin).origin; } catch { /* Same-origin default. */ }
  return resolveReportImageUrl(value, browserOrigin, mediaOrigin);
}
