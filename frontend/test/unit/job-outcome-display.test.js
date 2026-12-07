import assert from "node:assert/strict";
import test from "node:test";
import { jobOutcomeCopy } from "../../src/features/academic-jobs/jobOutcomeDisplay.js";

test("skipped results identify the student and subject, and explain how to fix missing marks", () => {
  assert.deepEqual(jobOutcomeCopy({ kind: "result.transition" }, {
    status: "skipped",
    student_name: "Ada Okafor",
    subject_name: "Mathematics",
    admission_number: "JSS-15",
    reason: "Every configured assessment component must be complete.",
  }), {
    student: "Ada Okafor",
    context: "Mathematics · Admission no. JSS-15",
    message: "Some required assessment marks are missing or incomplete. Complete them in Results, then submit again.",
  });
});

test("missing metadata never falls back to exposing a job record UUID", () => {
  const id = "78ac7e6c-0461-5ab0-87f2-c56de570ba92";
  assert.deepEqual(jobOutcomeCopy({ kind: "report.generate" }, {
    target_id: id, status: "skipped", reason: `Could not resolve ${id}.`,
  }), {
    student: "Student record unavailable", context: "", message: "Could not resolve the referenced record.",
  });
});

test("successful records distinguish the job operation", () => {
  const row = { status: "processed", student_name: "Ada Okafor" };
  assert.equal(jobOutcomeCopy({ kind: "result.transition", target_status: "approved" }, row).message, "Result approved");
  assert.equal(jobOutcomeCopy({ kind: "report.publish" }, row).message, "Report card published");
});
