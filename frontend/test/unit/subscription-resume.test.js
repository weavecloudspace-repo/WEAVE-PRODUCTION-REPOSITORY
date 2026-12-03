import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { createSubscriptionRefresh, getSubscriptionScope } from "../../src/features/subscriptions/subscriptionRefresh.js";
import { formatCurrentPlanName } from "../../src/features/subscriptions/subscriptionConfig.js";

const defer = () => {
  let resolve;
  let reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
};

const build = () => {
  const state = { scope: "school-a", token: "first", now: 1000, latest: null };
  const requests = [];
  const fetch = (kind) => ({ signal }) => {
    const task = defer();
    requests.push({ ...task, kind, signal });
    return task.promise;
  };
  const refresh = createSubscriptionRefresh({
    getScope: () => state.scope,
    getToken: () => state.token,
    getCurrent: fetch("current"),
    getEntitlements: fetch("entitlements"),
    getErrorMessage: (error) => error.message,
    update: (latest) => { state.latest = latest; },
    now: () => state.now,
  });
  return { state, requests, refresh };
};

test("an unknown plan is not called Free; confirmed Free still renders as Free", () => {
  assert.equal(formatCurrentPlanName(null), "Checking plan…");
  assert.equal(formatCurrentPlanName("   "), "Checking plan…");
  assert.equal(formatCurrentPlanName("free"), "Free");
  assert.equal(formatCurrentPlanName("free_trial"), "Free");
  assert.equal(formatCurrentPlanName("professional"), "Professional");
  assert.notEqual(
    getSubscriptionScope({ actor_type: "tenant_admin", sub: "admin-1", tenant_id: "a" }),
    getSubscriptionScope({ actor_type: "tenant_admin", sub: "admin-1", tenant_id: "b" }),
  );
  assert.equal(getSubscriptionScope({ actor_type: "teacher", sub: "1", tenant_id: "a" }), null);
});

test("a subscription read is not lost when routes change; resume is subscribed and scoped", async () => {
  const path = new URL("../../src/features/subscriptions/SubscriptionProvider.jsx", import.meta.url);
  const provider = await readFile(path, "utf8");
  assert.doesNotMatch(provider, /subscriptionLoadRequestedRef|requestIdleCallback/);
  assert.match(provider, /\[controller, scope, token, refreshSubscriptionState\]/);
  assert.match(provider, /addEventListener\("visibilitychange", onVisible\)/);
  assert.match(provider, /snapshot\?\.scope === scope/);
  const { state, refresh, requests } = build();
  const read = refresh.refresh();
  assert.equal(refresh.refresh({ silent: true }), read);
  await Promise.resolve();
  requests[0].resolve({ plan_code: "professional" });
  requests[1].resolve({ plan: "professional" });
  await read;
  assert.equal(state.latest.planCode, "professional");
});

test("a failed read is retried on a fresh token without inventing a downgrade", async () => {
  const { state, refresh, requests } = build();
  const first = refresh.refresh();
  await Promise.resolve();
  requests[0].resolve({ plan_code: "professional" });
  requests[1].resolve({ plan: "professional" });
  await first;

  state.now += 180_000;
  const background = refresh.refresh({ maxAgeMs: 120_000, silent: true });
  await Promise.resolve();
  requests[2].reject(new Error("Unauthorized"));
  requests[3].reject(new Error("Unauthorized"));
  await background;
  assert.equal(state.latest.planCode, "professional");

  state.token = "recovered";
  const recovered = refresh.refresh({ maxAgeMs: 120_000, silent: true });
  await Promise.resolve();
  requests[4].resolve(null);
  requests[5].resolve({ plan: "free" });
  await recovered;
  assert.equal(state.latest.planCode, "free");
});

test("token replacement and school switching cannot apply outdated results", async () => {
  const { state, refresh, requests } = build();
  const first = refresh.refresh({ silent: true });
  await Promise.resolve();
  state.token = "new-token";
  const second = refresh.refresh({ silent: true });
  await Promise.resolve();
  assert.equal(requests[0].signal.aborted, true);

  state.scope = "school-b";
  state.token = "school-b-token";
  const scoped = refresh.refresh({ silent: true });
  await Promise.resolve();
  assert.equal(state.latest.planCode, null);
  requests[0].resolve({ plan_code: "professional" });
  requests[1].resolve({ plan: "professional" });
  requests[2].resolve({ plan_code: "enterprise" });
  requests[3].resolve({ plan: "enterprise" });
  assert.equal(await first, null);
  assert.equal(await second, null);
  assert.equal(state.latest.planCode, null);
  requests[4].resolve(null);
  requests[5].resolve({ plan: "free" });
  await scoped;
  assert.equal(state.latest.scope, "school-b");
  assert.equal(state.latest.planCode, "free");
  refresh.clear();
  assert.equal(state.latest.scope, null);
});

test("payment verification supersedes a read started before payment", async () => {
  const verify = await readFile(
    new URL("../../src/pages/admin/SubscriptionVerifyPage.jsx", import.meta.url),
    "utf8",
  );
  assert.match(verify, /await verification\.current\.promise[\s\S]*refreshSubscriptionState\(\{ silent: true, force: true \}\)/);

  const { state, refresh, requests } = build();
  const oldRead = refresh.refresh({ silent: true });
  await Promise.resolve();
  const afterPayment = refresh.refresh({ silent: true, force: true });
  assert.notEqual(afterPayment, oldRead);
  assert.equal(requests[0].signal.aborted, true);
  assert.equal(requests[1].signal.aborted, true);
  assert.equal(refresh.refresh({ silent: true, maxAgeMs: 120_000 }), afterPayment);

  await Promise.resolve();
  requests[2].resolve({ plan_code: "professional" });
  requests[3].resolve({ plan: "professional", features: { cbt_pairing: true } });
  assert.equal((await afterPayment).planCode, "professional");
  requests[0].resolve(null);
  requests[1].resolve({ plan: "free", features: { cbt_pairing: false } });
  assert.equal(await oldRead, null);
  assert.equal(state.latest.planCode, "professional");
  assert.equal(state.latest.entitlements.features.cbt_pairing, true);
});

test("an explicit post-mutation refresh also ignores a recent successful read", async () => {
  const { refresh, requests } = build();
  const read = refresh.refresh();
  await Promise.resolve();
  requests[0].resolve(null);
  requests[1].resolve({ plan: "free" });
  await read;
  const cached = await refresh.refresh({ maxAgeMs: 120_000 });
  assert.equal(cached.planCode, "free");
  assert.equal(requests.length, 2);

  const forced = refresh.refresh({ force: true, maxAgeMs: 120_000 });
  await Promise.resolve();
  assert.equal(requests.length, 4);
  requests[2].resolve({ plan_code: "professional" });
  requests[3].resolve({ plan: "professional" });
  assert.equal((await forced).planCode, "professional");
});
