import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const service = readFileSync(new URL("../../src/services/runtimeConfigService.js", import.meta.url), "utf8");

function makeRuntime(get) {
  const window = new EventTarget();
  const source = service
    .replace('import { api } from "./api";', "")
    .replaceAll("export const ", "const ");
  return runInNewContext(source + `
    ({ getRuntimeConfigReadiness, getRuntimeConfigSnapshot, loadRuntimeConfig,
      subscribeRuntimeConfigReadiness });
  `, { api: { get }, window, CustomEvent: Event });
}

test("the existing shared runtime request settles before a feature fallback can reject cold entry", async () => {
  let complete;
  let calls = 0;
  const runtime = makeRuntime(() => {
    calls += 1;
    return new Promise((resolve) => { complete = resolve; });
  });
  assert.equal(runtime.getRuntimeConfigSnapshot().features.attendance, false);
  assert.equal(runtime.getRuntimeConfigReadiness(), "idle");
  const states = [];
  const unscope = runtime.subscribeRuntimeConfigReadiness(() =>
    states.push(runtime.getRuntimeConfigReadiness())
  );
  const bootstrap = runtime.loadRuntimeConfig();
  const guardedRoute = runtime.loadRuntimeConfig();
  assert.equal(calls, 1);
  assert.equal(runtime.getRuntimeConfigReadiness(), "loading");
  complete({ features: { attendance: true } });
  await Promise.all([bootstrap, guardedRoute]);
  assert.equal(runtime.getRuntimeConfigSnapshot().features.attendance, true);
  assert.deepEqual(states, ["loading", "ready"]);
  unscope();
});

test("runtime failure does not grant access, retry settles, and a failed background check does not re-arm startup", async () => {
  let calls = 0;
  const runtime = makeRuntime(() => {
    calls += 1;
    if (calls === 2) return Promise.resolve({ features: { messaging: true } });
    return Promise.reject(new Error("offline"));
  });
  await runtime.loadRuntimeConfig();
  assert.equal(runtime.getRuntimeConfigReadiness(), "error");
  assert.equal(runtime.getRuntimeConfigSnapshot().features.messaging, false);
  const retry = runtime.loadRuntimeConfig();
  assert.equal(runtime.getRuntimeConfigReadiness(), "loading");
  await retry;
  assert.equal(runtime.getRuntimeConfigReadiness(), "ready");
  assert.equal(runtime.getRuntimeConfigSnapshot().features.messaging, true);
  await runtime.loadRuntimeConfig();
  assert.equal(runtime.getRuntimeConfigReadiness(), "ready");
  assert.equal(runtime.getRuntimeConfigSnapshot().features.messaging, true);
});
