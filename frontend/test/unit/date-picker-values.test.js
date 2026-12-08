import assert from "node:assert/strict";
import test from "node:test";
import { addDays, addMonths, dateKey, formatTime, readDate } from "../../src/components/ui/datePickerValues.js";

test("calendar movement is date-only, including leap day and daylight saving boundaries", () => {
  assert.equal(dateKey(addDays(readDate("2024-02-28"), 1)), "2024-02-29");
  assert.equal(dateKey(addDays(readDate("2026-03-08"), 1)), "2026-03-09");
  assert.equal(dateKey(addDays(readDate("2026-12-31"), 1)), "2027-01-01");
  assert.equal(dateKey(readDate("0001-01-01")), "0001-01-01");
  assert.equal(readDate("2026-02-29"), null);
  assert.equal(readDate("2026-13-01"), null);
});

test("month and year navigation clamp to the correct last day", () => {
  assert.equal(dateKey(addMonths(readDate("2024-01-31"), 1)), "2024-02-29");
  assert.equal(dateKey(addMonths(readDate("2024-02-29"), 12)), "2025-02-28");
  assert.equal(dateKey(addMonths(readDate("2026-01-31"), -1)), "2025-12-31");
});

test("24-hour inputs preserve local clock values and reject invalid time", () => {
  assert.equal(formatTime("0", "5"), "00:05");
  assert.equal(formatTime("23", "59"), "23:59");
  for (const [hour, minute] of [["24", "00"], ["12", "60"], ["", "0"], ["-1", "03"]]) {
    assert.equal(formatTime(hour, minute), "");
  }
});
