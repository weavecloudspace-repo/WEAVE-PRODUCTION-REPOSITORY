import assert from "node:assert/strict";
import test from "node:test";
import {
  MIN_JOB_PRESENTATION_MS,
  remainingJobPresentation,
  rememberJobAcknowledgement,
  waitForJobPresentation,
} from "../../src/features/academic-jobs/jobPresentation.js";

test("fast result, report and import jobs keep a 1.4-second acknowledgement window", () => {
  for (const [id, status] of [["result", "completed"], ["report", "completed"], ["import", "partially_completed"]]) {
    const ackTime = 10;
    rememberJobAcknowledgement(id, ackTime);
    assert.equal(remainingJobPresentation([{ id, status }], ackTime + 0.3), MIN_JOB_PRESENTATION_MS - 0.3);
    assert.equal(remainingJobPresentation([{ id, status }], ackTime + 1400), 0);
  }
});

test("slow, historical and still-running jobs are not artificially delayed", () => {
  rememberJobAcknowledgement("slow", 2000);
  assert.equal(remainingJobPresentation([{ id: "slow", status: "completed" }], 5000), 0);
  assert.equal(remainingJobPresentation([{ id: "old", status: "completed" }], 2050), 0);
  assert.equal(remainingJobPresentation([{ id: "slow", status: "running" }], 2050), 0);
});

test("navigation aborts a presentation hold immediately", async () => {
  rememberJobAcknowledgement("cancelled-view");
  const controller = new AbortController();
  const hold = waitForJobPresentation([{ id: "cancelled-view", status: "completed" }], controller.signal);
  assert.ok(hold instanceof Promise);
  controller.abort();
  await hold;
  assert.equal(waitForJobPresentation([{ id: "cancelled-view", status: "completed" }], controller.signal), undefined);
});
