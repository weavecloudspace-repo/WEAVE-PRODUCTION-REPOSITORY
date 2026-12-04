import assert from "node:assert/strict";
import test from "node:test";

import { recordedMarkResultHref } from "./recordedMarkResultHref.js";

test("a blocking mark links to Results with its exact period, class, subject and admission number", () => {
  const href = recordedMarkResultHref({
    class_id: "class", subject_id: "subject", student_name: "Ada Example", admission_number: "ADM / 01",
  }, "session", "term");
  const url = new URL(href, "https://weavecloudspace.example");
  assert.equal(url.pathname, "/admin/academic/results");
  assert.deepEqual(Object.fromEntries(url.searchParams), {
    view: "overview",
    class_id: "class",
    academic_session_id: "session",
    academic_term_id: "term",
    search: "ADM / 01",
    subject_id: "subject",
  });
});

test("a mark with no admission number uses the student name", () => {
  const href = recordedMarkResultHref({ class_id: "class", student_name: "Ada Example" }, "session", "term");
  assert.equal(new URL(href, "https://weavecloudspace.example").searchParams.get("search"), "Ada Example");
});
