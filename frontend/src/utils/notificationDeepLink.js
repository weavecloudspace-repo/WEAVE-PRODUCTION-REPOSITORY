export const NOTIFICATION_QUERY_KEY = "notification";

export function notificationInboxHref(path, id) {
  const [pathname, query] = path.split("?", 2);
  const params = new URLSearchParams(query);
  params.set(NOTIFICATION_QUERY_KEY, id);
  return `${pathname}?${params.toString()}`;
}

export const isNotificationId = (value) =>
  /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(value || "");

export function notificationActionHref(path) {
  if (typeof path !== "string" || !path.startsWith("/") || path.startsWith("//") || path.includes("\\")) return null;
  if (Array.from(path).some((character) => character.charCodeAt(0) < 32 || character.charCodeAt(0) === 127)) return null;
  return path;
}
