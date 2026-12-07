import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";
import { webcrypto as crypto } from "node:crypto";
import { rememberJobAcknowledgement } from "../../src/features/academic-jobs/jobPresentation.js";

const source = readFileSync(new URL("../../src/services/academicJobsService.js", import.meta.url), "utf8")
  .replace(/^import[^\n]+\n/gm, "")
  .replaceAll("export const", "const");

function withApi(api) {
  const bucket = new Map();
  const events = [];
  const service = runInNewContext(`${source}\nacademicJobsService`, {
    rememberJobAcknowledgement, crypto, TextEncoder, URLSearchParams, CustomEvent, api,
    authSession: { getUser: () => ({ tenant_id: "tenant", id: "admin" }) },
    window: {
      sessionStorage: {
        getItem: (key) => bucket.get(key),
        setItem: (key, value) => bucket.set(key, value),
        removeItem: (key) => bucket.delete(key),
      },
      dispatchEvent: (event) => events.push(event),
    },
  });
  return { service, events };
}

test("an uncertain acknowledgement retries the same operation ID", async () => {
  const seen = [];
  const { service, events } = withApi({
    post: async (url, body) => {
      assert.equal(url, "/tenant-admin/academic/jobs");
      seen.push(body.request_id);
      if (seen.length === 1) throw new Error("Network disconnected");
      return { id: "backend-job", kind: body.kind, status: "queued" };
    },
  });
  const payload = { class_id: "class1", target_status: "locked" };
  await assert.rejects(service.enqueue("result.transition", payload), /Network disconnected/);
  await service.enqueue("result.transition", payload);
  assert.equal(seen[0], seen[1]);
  assert.equal(events[0].detail.id, "backend-job");
  await service.enqueue("result.transition", payload);
  assert.notEqual(seen[2], seen[1]);
});

test("job list and detail carry server pagination and encode the selected ID", async () => {
  const urls = [];
  const { service } = withApi({ get: async (url) => { urls.push(url); return {}; } });
  await service.list({ category: "reports", active: true, limit: 25, offset: 50 });
  await service.detail("a&b", { offset: 25, limit: 25 });
  assert.equal(urls[0], "/tenant-admin/academic/jobs?limit=25&offset=50&category=reports&active=true");
  assert.equal(urls[1], "/tenant-admin/academic/jobs/a%26b?offset=25&limit=25");
});


test("clearing completed history is a category-scoped request", async () => {
  const urls = [];
  const { service } = withApi({ delete: async (url) => { urls.push(url); return { cleared: 2 }; } });
  assert.equal((await service.clearCompletedHistory("reports")).cleared, 2);
  await service.clearCompletedHistory("results");
  assert.deepEqual(urls, [
    "/tenant-admin/academic/jobs/history?category=reports",
    "/tenant-admin/academic/jobs/history?category=results",
  ]);
});
