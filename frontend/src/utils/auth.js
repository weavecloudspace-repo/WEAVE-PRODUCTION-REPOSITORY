import { authSession } from "../services/api";

export const getTokenPayload = (token) => {
  try {
    const payload = token.split(".")[1];
    const normalizedPayload = payload.replace(/-/g, "+").replace(/_/g, "/");
    const padding = "=".repeat((4 - (normalizedPayload.length % 4)) % 4);
    return JSON.parse(atob(`${normalizedPayload}${padding}`));
  } catch {
    return null;
  }
};

export const getStoredTokenPayload = () => {
  const token = authSession.getToken();
  if (!token) return null;

  const payload = getTokenPayload(token);
  if (!payload) {
    authSession.clear();
    return null;
  }

  return payload;
};

export const getValidTokenPayload = () => {
  const payload = getStoredTokenPayload();
  if (!payload || !authSession.isTokenValid()) {
    return null;
  }

  return payload;
};
