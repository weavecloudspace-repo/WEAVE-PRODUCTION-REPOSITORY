import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { createJobBatchProgress, jobBatchLabel } from "../../src/features/academic-jobs/jobBatchProgress.js";
import { shouldSoundForNotification } from "../../src/utils/dashboardSounds.js";

test("the ring counts the active burst across job types and retains verified outcomes", () => {
  const batch = createJobBatchProgress();
  const jobs = [
    { id: "one", kind: "result.transition", status: "queued" },
    { id: "two", kind: "import", status: "running" },
    { id: "three", kind: "report.generate", status: "running" },
    { id: "four", kind: "report.publish", status: "queued" },
    { id: "five", kind: "result.transition", status: "running" },
  ];
  batch.observe(jobs);
  batch.observe(jobs.slice(3));
  assert.deepEqual(batch.snapshot(), { total: 5, completed: 0, attention: 0, remaining: 5 });
  batch.settle("academic:one", "completed");
  batch.settle("import:two", "completed");
  batch.settle("academic:three", "completed");
  assert.deepEqual(batch.snapshot(), { total: 5, completed: 3, attention: 0, remaining: 2 });
  assert.equal(jobBatchLabel(batch.snapshot()), "3 of 5 complete");
  batch.settle("academic:four", "failed");
  batch.settle("academic:five", "partially_completed");
  assert.equal(jobBatchLabel(batch.snapshot()), "3 of 5 complete · 2 need attention");
  batch.observe([{ id: "six", kind: "import", status: "queued" }]);
  assert.deepEqual(batch.snapshot(), { total: 1, completed: 0, attention: 0, remaining: 1 });
});

test("unconfirmed jobs are not reported as finished and retries count once", () => {
  const batch = createJobBatchProgress();
  batch.verify("import:fast");
  batch.settle("import:fast");
  assert.equal(batch.snapshot().total, 0);
  batch.observe([{ id: "again", kind: "import", status: "running" }]);
  batch.settle("import:again", "failed");
  batch.observe([{ id: "again", kind: "import", status: "queued" }], { acknowledged: true });
  assert.deepEqual(batch.snapshot(), { total: 1, completed: 0, attention: 0, remaining: 1 });
});

test("new inbox sounds are deduplicated and imports don't chime twice", () => {
  const seen = new Set();
  const incoming = (id, source_type = "notice", type = "notification.created") => ({
    type, data: { notification_id: id, source_type },
  });
  assert.equal(shouldSoundForNotification(incoming("a"), true, seen), true);
  assert.equal(shouldSoundForNotification(incoming("a"), true, seen), false);
  assert.equal(shouldSoundForNotification(incoming("b", "bulk_import"), true, seen), false);
  assert.equal(shouldSoundForNotification(incoming("c", "bulk_import"), false, seen), true);
  assert.equal(shouldSoundForNotification(incoming("d", "notice", "notification.updated"), true, seen), false);
});

test("chimes require browser interaction, respect mute, and stay quiet in other tabs", async () => {
  let notes = 0;
  const doc = { visibilityState: "visible", hasFocus: () => true };
  const saved = new Map();
  class AudioContext {
    state = "running";
    currentTime = 1;
    createOscillator() {
      return { frequency: {}, connect() {}, start() { notes += 1; }, stop() {} };
    }
    createGain() {
      return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect() {} };
    }
  }
  const source = await readFile(new URL("../../src/utils/dashboardSounds.js", import.meta.url), "utf8");
  const sound = runInNewContext(source.replaceAll("export ", "") +
    "\n({playDashboardSound, unlockDashboardSounds, setDashboardSoundsEnabled})", {
    window: { AudioContext, localStorage: { getItem: (k) => saved.get(k), setItem: (k, v) => saved.set(k, v) } },
    document: doc,
  });
  assert.equal(sound.playDashboardSound("job"), false);
  sound.unlockDashboardSounds({ isTrusted: false });
  assert.equal(sound.playDashboardSound("job"), false);
  sound.unlockDashboardSounds({ isTrusted: true });
  assert.equal(sound.playDashboardSound("job"), true);
  assert.equal(notes, 2);
  assert.equal(sound.playDashboardSound("notice"), false);
  doc.visibilityState = "hidden";
  assert.equal(sound.playDashboardSound("job"), false);
  doc.visibilityState = "visible";
  sound.setDashboardSoundsEnabled(false);
  assert.equal(sound.playDashboardSound("job"), false);
  assert.equal(notes, 2);
});

test("a late active-list response cannot erase an already received outcome", () => {
  const batch = createJobBatchProgress();
  const old = { id: "imported", kind: "import", status: "running", updated_at: "2026-12-07T10:00:00Z" };
  batch.observe([old]);
  batch.settle("import:imported", "completed", { finished_at: "2026-12-07T10:00:01Z" });
  batch.observe([old]);
  batch.settle("import:imported"); // A duplicate detail read found no new outcome.
  assert.equal(batch.snapshot().completed, 1);
  batch.observe([{ ...old, status: "queued", updated_at: "2026-12-07T10:00:02Z" }]);
  assert.equal(batch.snapshot().remaining, 1);
  assert.equal(batch.snapshot().completed, 0);
});
