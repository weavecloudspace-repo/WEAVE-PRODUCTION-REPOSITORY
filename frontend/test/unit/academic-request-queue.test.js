import assert from "node:assert/strict";
import test from "node:test";
import { createAcademicRequestQueue } from "../../src/utils/academicRequestQueue.js";

function fixture() {
  let time = 0;
  let nextId = 0;
  const timers = new Map();
  const calls = [];
  const queue = createAcademicRequestQueue({
    now: () => time,
    setTimer: (run, delay) => {
      const id = ++nextId;
      timers.set(id, { run, at: time + delay });
      return id;
    },
    clearTimer: (id) => timers.delete(id),
    load: (options) => new Promise((resolve, reject) => calls.push({ ...options, resolve, reject })),
  });
  return {
    queue, calls, timers,
    advance(ms) {
      time += ms;
      for (const [id, timer] of timers) {
        if (timer.at <= time) {
          timers.delete(id);
          timer.run();
        }
      }
    },
  };
}

test("event bursts never interrupt a foreground filter read and collapse to one trailing refresh", async () => {
  const { queue, calls } = fixture();
  const foreground = queue.request();
  const pending = queue.request({ quiet: true, refreshRoster: false });
  for (let i = 0; i < 50; i++) queue.request({ quiet: true, refreshRoster: i === 10 });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].signal.aborted, false);
  calls[0].resolve();
  await foreground;
  assert.equal(calls.length, 2);
  assert.equal(calls[1].quiet, true);
  assert.equal(calls[1].refreshRoster, true);
  calls[1].resolve();
  await pending;
  queue.stop();
});

test("quiet refreshes are single-flight, rate-limited and reconcile the final burst", async () => {
  const { queue, calls, advance } = fixture();
  const first = queue.request({ quiet: true });
  const trailing = queue.request({ quiet: true });
  queue.request({ quiet: true });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].signal.aborted, false);
  calls[0].resolve();
  await first;
  advance(1999);
  assert.equal(calls.length, 1);
  advance(1);
  assert.equal(calls.length, 2);
  calls[1].resolve();
  await trailing;
  queue.stop();
});

test("a new foreground read preempts a background read without letting old completion release the queue", async () => {
  const { queue, calls, advance } = fixture();
  const first = queue.request({ quiet: true });
  const foreground = queue.request();
  assert.equal(calls[0].signal.aborted, true);
  const trailing = queue.request({ quiet: true });
  calls[0].resolve();
  await first;
  advance(2000);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].signal.aborted, false);
  calls[1].resolve();
  await foreground;
  assert.equal(calls.length, 3);
  calls[2].resolve();
  await trailing;
  queue.stop();
});

test("scope disposal cancels requests and drops queued events", async () => {
  const { queue, calls, advance, timers } = fixture();
  const foreground = queue.request();
  const pending = queue.request({ quiet: true });
  queue.stop();
  assert.equal(calls[0].signal.aborted, true);
  await pending;
  calls[0].resolve();
  await foreground;
  advance(10000);
  assert.equal(calls.length, 1);
  assert.equal(timers.size, 0);
});

test("failed quiet reads release the queue and preserve a final pending refresh", async () => {
  const { queue, calls, advance } = fixture();
  const first = queue.request({ quiet: true });
  const trailing = queue.request({ quiet: true });
  calls[0].reject(new Error("temporary network failure"));
  await first;
  advance(2000);
  assert.equal(calls.length, 2);
  calls[1].resolve();
  await trailing;
  queue.stop();
});

test("an explicit post-save reconciliation can remain quiet without waiting for the background interval", async () => {
  const { queue, calls } = fixture();
  const first = queue.request({ quiet: true });
  const saved = queue.request({ quiet: true, priority: true });
  assert.equal(calls[0].signal.aborted, true);
  assert.equal(calls.length, 2);
  assert.equal(calls[1].quiet, true);
  calls[0].resolve();
  await first;
  calls[1].resolve();
  await saved;
  queue.stop();
});
