export function stampCaption(isoDate) {
  if (!isoDate) return "Preview · Date added on publication";
  // The API freezes a school-local calendar date. Never shift it to the viewer's zone.
  return "Published " + new Intl.DateTimeFormat("en-GB", {
    day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
  }).format(new Date(isoDate + "T00:00:00Z"));
}
