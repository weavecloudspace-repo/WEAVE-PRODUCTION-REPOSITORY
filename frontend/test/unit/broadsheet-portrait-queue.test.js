import assert from "node:assert/strict";
import test from "node:test";
import { createBroadsheetPortraitQueue } from "../../src/features/report-comments/broadsheetPortraitQueue.js";

const scope = { class_id: "class", academic_session_id: "session", academic_term_id: "term" };
const photo = "data:image/png;base64,eA==";
const direct = (id, signature = 1) => `https://assets.example/passport/${id}?sig=${signature}`;

test("batches only requested portraits, with predictable bounds", async () => {
  const calls = [];
  const queue = createBroadsheetPortraitQueue(async (params) => {
    calls.push(params);
    return { portrait_data_urls: Object.fromEntries(params.student_ids.map((id) => [id, photo])) };
  }, { delay: 1 });
  const ids = Array.from({ length: 8 }, (_, i) => String(i));
  assert.deepEqual(await Promise.all(ids.map((id) => queue.request(scope, id, direct(id)))), ids.map(() => photo));
  assert.deepEqual(calls.map(({ student_ids }) => student_ids.length), [6, 2]);
  assert.equal(await queue.request(scope, "0", direct("0", 2)), photo);
  assert.equal(calls.length, 2, "a new signature for the same portrait does not redownload it");
  assert.equal(queue.get({ ...scope, class_id: "other" }, "0", direct("0")), null);
  assert.equal(queue.get(scope, "0", direct("replacement")), null);
  queue.clear();
  assert.equal(queue.get(scope, "0", direct("0")), null);
});

test("direct URLs are reused across mounts and never extended by a cache hit", () => {
  const queue = createBroadsheetPortraitQueue(() => assert.fail("direct cache should not fetch"));
  queue.rememberDirect(scope, "a", direct("a"), direct("a"));
  assert.equal(queue.get(scope, "a", direct("a", 2)), direct("a"));
  queue.drop(scope, "a", direct("a", 2));
  assert.equal(queue.get(scope, "a", direct("a")), null);
  queue.clear();
});

test("session changes prevent an in-flight response from restoring photos", async () => {
  let finish;
  let started;
  const entered = new Promise((resolve) => { started = resolve; });
  const queue = createBroadsheetPortraitQueue(() => new Promise((resolve) => {
    finish = resolve;
    started();
  }), { delay: 1 });
  const request = queue.request(scope, "a", direct("a"));
  await entered;
  queue.clear();
  finish({ portrait_data_urls: { a: photo } });
  assert.equal(await request, null);
  assert.equal(queue.get(scope, "a", direct("a")), null);
});

test("expired and canceled requests do not retain data or make extra calls", async () => {
  let calls = 0;
  const queue = createBroadsheetPortraitQueue(async () => {
    calls++;
    return { portrait_data_urls: { a: photo } };
  }, { delay: 1, ttl: 5 });
  const controller = new AbortController();
  const request = queue.request(scope, "a", direct("a"), controller.signal);
  controller.abort();
  assert.equal(await request, null);
  assert.equal(calls, 0);
  assert.equal(await queue.request(scope, "a", direct("a")), photo);
  await new Promise((resolve) => setTimeout(resolve, 20));
  assert.equal(queue.get(scope, "a", direct("a")), null);
  queue.clear();
});
