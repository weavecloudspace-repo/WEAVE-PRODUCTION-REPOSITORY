// Dates here are civil dates. UTC is used only for calendar arithmetic, never
// to convert the selected local value into an instant.
export function calendarDate(year, month, day = 1) {
  const date = new Date(0);
  date.setUTCFullYear(year, month, day);
  return date;
}
export const pad = (number) => String(number).padStart(2, "0");
export const dateKey = (date) =>
  `${String(date.getUTCFullYear()).padStart(4, "0")}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
export const readDate = (value) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value ?? "");
  if (!match || Number(match[1]) === 0) return null;
  const date = calendarDate(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return dateKey(date) === value ? date : null;
};
export const addDays = (date, days) =>
  calendarDate(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate() + days);
export function addMonths(date, months) {
  const first = calendarDate(date.getUTCFullYear(), date.getUTCMonth() + months);
  const last = calendarDate(first.getUTCFullYear(), first.getUTCMonth() + 1, 0);
  return addDays(first, Math.min(date.getUTCDate(), last.getUTCDate()) - 1);
}

export function formatTime(hour, minute) {
  if (!/^\d{1,2}$/.test(hour) || !/^\d{1,2}$/.test(minute) || Number(hour) > 23 || Number(minute) > 59) return "";
  return `${pad(hour)}:${pad(minute)}`;
}
