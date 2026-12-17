import assert from "node:assert/strict";
import test from "node:test";
import { loadReportCardImages, resolveReportImageUrl } from "../../src/utils/reportCardImages.js";
import { reportCardIdentity } from "../../src/utils/reportCardIdentity.js";

const png = new Blob([Uint8Array.of(1, 2, 3)], { type: "image/png" });

test("resolves storage media through the API origin and rejects executable protocols", () => {
  const web = "https://staging.example";
  const api = "https://api.staging.example";
  assert.equal(resolveReportImageUrl("/media/photo.png", web, api), api + "/media/photo.png");
  assert.equal(resolveReportImageUrl("https://cdn.example/signed.png?sig=123", web, api), "https://cdn.example/signed.png?sig=123");
  assert.equal(resolveReportImageUrl("javascript:alert(1)", web, api), null);
  assert.equal(resolveReportImageUrl("https://user:pass@cdn.example/", web, api), null);
});

test("uses existing links without forwarding cookies and falls back only for the unavailable asset", async () => {
  const received = [];
  const fallback = [];
  const result = await loadReportCardImages({
    school_logo_url: "https://cdn.example/logo.png",
    student_passport_photo_url: "https://cdn.example/photo.png?sig=expiry",
  }, {
    fetchImage: (url, init) => {
      assert.equal(init.credentials, "omit");
      assert.equal(init.referrerPolicy, "no-referrer");
      received.push(url);
      if (url.includes("photo.png")) throw new TypeError("Missing CORS");
      return new Response(png);
    },
    rasterize: async (blob, kind) => `local:${kind}:${blob.size}`,
    fallback: async (kind) => { fallback.push(kind); return png; },
  });
  assert.deepEqual(received, ["https://cdn.example/logo.png", "https://cdn.example/photo.png?sig=expiry"]);
  assert.deepEqual(fallback, ["passport"]);
  assert.deepEqual(result, { images: { logo: "local:logo:3", passport: "local:passport:3" }, missing: [] });
});

test("a corrupt or oversized image does not prevent preparing the report", async () => {
  const result = await loadReportCardImages({ school_logo_url: "https://cdn.example/logo" }, {
    fetchImage: async () => new Response(new Uint8Array(2 * 1024 * 1024 + 1), { headers: { "Content-Type": "image/png" } }),
    rasterize: () => assert.fail("Oversized bytes must not be decoded"),
    fallback: async () => new Blob(["unsupported"], { type: "text/html" }),
  });
  assert.deepEqual(result, { images: { logo: null, passport: null }, missing: ["school logo"] });
});

test("the identity layout keeps student identifiers and academic summary in labeled groups", () => {
  const groups = reportCardIdentity({
    student_name: "Synthetic Student", admission_number: "STUDENT-1",
    class_name: "JSS1", class_arm: "A", average_score: 0, total_score: 0,
    position: 1, position_out_of: 18,
  });
  assert.deepEqual(groups.map((group) => group.map(({ label }) => label)), [
    ["Student", "Admission number", "Class", "Department"],
    ["Average", "Total score", "Class position", "Class teacher"],
  ]);
  assert.deepEqual(groups.map((group) => group.map(({ value }) => value)), [
    ["Synthetic Student", "STUDENT-1", "JSS1 A", "General"], ["0 / 100", "0", "1/18", "—"],
  ]);
});

test("stamps are mandatory, use the authenticated preview and never use an external URL", async () => {
  const card = { has_school_stamp: true, school_stamp_url: "https://example.invalid/leak" };
  await assert.rejects(loadReportCardImages(card), /format or size/);
  const result = await loadReportCardImages(card, {
    stampBlob: png,
    rasterize: async (blob, kind) => { assert.equal(blob, png); return kind; },
    fetchImage: () => assert.fail("No external stamp fetch"),
  });
  assert.equal(result.images.stamp, "stamp");
  assert.deepEqual(result.missing, []);
});
