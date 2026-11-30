import assert from "node:assert/strict";
import test from "node:test";
import { createAuthRefreshCoordinator, SessionChangedError } from "../../src/services/authRefreshCoordinator.js";
import { MemoryStorage } from "../support/browserHarness.js";

function environment() {
  const storage = new MemoryStorage();
  let tail = Promise.resolve();
  let counter = 0;
  const locks = {
    request: (_name, _options, callback) => {
      const next = tail.then(callback);
      tail = next.catch(() => {});
      return next;
    },
  };
  function tab(transport, initial = "session:old") {
    let token = initial;
    let rejected = 0;
    const coordinator = createAuthRefreshCoordinator({
      storage, locks, uuid: () => String(++counter),
      getToken: () => token,
      getIdentity: (value) => value?.split(":")[0] || null,
      isFresh: (value) => value?.endsWith(":new"),
      transport,
      applyToken: (value) => { token = value; },
      onSessionChanged: () => { token = null; },
      onRejected: () => { rejected++; token = null; },
    });
    return { coordinator, getToken: () => token, getRejected: () => rejected };
  }
  return { tab, storage };
}

test("single-flight coordinates bootstrap and API refresh", async () => {
  const { tab } = environment();
  const calls = [];
  const a = tab(async (_operation, metadata) => { calls.push(metadata); return "session:new"; });
  const [first, second] = await Promise.all([
    a.coordinator.refresh({ trigger: "bootstrap" }),
    a.coordinator.refresh({ force: true, rejectedToken: "session:old", trigger: "unauthorized" }),
  ]);
  assert.equal(first, second);
  assert.deepEqual(calls, [{ trigger: "bootstrap", isRetry: false }]);
});

test("a restart retains the pending idempotency key after a lost response", async () => {
  const { tab } = environment();
  const operations = [];
  const metadata = [];
  const first = tab(async (operation, context) => {
    operations.push(operation);
    metadata.push(context);
    throw new Error("network unavailable");
  });
  await assert.rejects(first.coordinator.refresh({ trigger: "scheduled" }), /network unavailable/);
  assert.equal(first.getRejected(), 0);
  const restarted = tab(async (operation, context) => {
    operations.push(operation);
    metadata.push(context);
    return "session:new";
  }, null);
  await restarted.coordinator.refresh({ trigger: "bootstrap" });
  assert.equal(operations[0], operations[1]);
  assert.deepEqual(metadata, [
    { trigger: "scheduled", isRetry: false },
    { trigger: "bootstrap", isRetry: true },
  ]);
  assert.equal(restarted.getToken(), "session:new");
});

test("cookie-mutating transitions wait for an in-flight refresh", async () => {
  const { tab } = environment();
  const order = [];
  let finish;
  const a = tab(async () => {
    order.push("refresh");
    await new Promise((resolve) => { finish = resolve; });
    order.push("rotated");
    return "session:new";
  });
  const refresh = a.coordinator.refresh();
  await new Promise((resolve) => setImmediate(resolve));
  const logout = a.coordinator.transition(
    async () => { order.push("logout"); },
    () => {},
    { logout: true },
  );
  finish();
  await Promise.all([refresh, logout]);
  assert.deepEqual(order, ["refresh", "rotated", "logout"]);
});

test("a stale session cannot replay an API request after membership change", async () => {
  const { tab } = environment();
  const a = tab(async () => "session:new");
  await a.coordinator.refresh();
  const epoch = a.coordinator.capture();
  await a.coordinator.transition(async () => ({ access_token: "other:new" }), () => {});
  assert.throws(() => a.coordinator.assertTokenCurrent("session:new", epoch), SessionChangedError);
});

test("a forced refresh never reuses a token rejected while a freshness check is queued", async () => {
  const { tab } = environment();
  let calls = 0;
  const a = tab(async () => { calls++; return "session:replacement"; }, "session:new");
  const first = a.coordinator.refresh({ trigger: "visibility" });
  const forced = a.coordinator.refresh({ force: true, rejectedToken: "session:new" });
  assert.equal(await first, "session:new");
  assert.equal(await forced, "session:replacement");
  assert.equal(calls, 1);
});

test("queued tabs acknowledge a completed operation without waiting for a broadcast", async () => {
  const { tab, storage } = environment();
  const operations = [];
  const transport = async (operation, context) => {
    operations.push({ operation, ...context });
    return "session:new";
  };
  const a = tab(transport);
  const b = tab(transport);
  await Promise.all([
    a.coordinator.refresh({ force: true, rejectedToken: "session:old" }),
    b.coordinator.refresh({ force: true, rejectedToken: "session:old" }),
  ]);
  assert.equal(operations.length, 2);
  assert.equal(operations[0].operation, operations[1].operation);
  assert.equal(operations[1].isRetry, true);
  assert.equal(b.getToken(), "session:new");
  assert.doesNotMatch(storage.getItem("weave:auth:coordination:v1"), /session:new/);
});

test("malformed persisted state fails closed while explicit login can recover", async () => {
  for (const raw of ["{", "null", "[]", '{"epoch":42}', '{"pending":{}}']) {
    const { tab, storage } = environment();
    storage.setItem("weave:auth:coordination:v1", raw);
    const a = tab(async () => { throw new Error("must not rotate"); });
    await assert.rejects(a.coordinator.refresh(), (error) => error.status === 401);
    assert.equal(a.getRejected(), 1);
    await a.coordinator.transition(async () => ({ access_token: "other:new" }), () => {});
    assert.equal(typeof a.coordinator.capture(), "string");
  }
});
