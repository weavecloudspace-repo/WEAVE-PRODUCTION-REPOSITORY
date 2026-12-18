import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { reportCardPreviewParams } from "../../src/components/shared/reportCardPreviewParams.js";

const read = (path) => readFile(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("opening and closing a report preserves the list session, term and filters", () => {
  const list = new URLSearchParams("view=overview&class_id=grade-6&academic_term_id=second");
  const preview = reportCardPreviewParams(list, "report");
  assert.equal(preview.get("preview"), "report");
  assert.equal(list.has("preview"), false);
  assert.equal(reportCardPreviewParams(preview).toString(), list.toString());
});

test("parent preview pins the child scope without leaking it into other reports", () => {
  const first = reportCardPreviewParams("view=overview", "report-1", "child-A");
  assert.equal(first.get("preview_child"), "child-A");
  const next = reportCardPreviewParams(first, "report-2", "child-B");
  assert.equal(next.get("preview_child"), "child-B");
  assert.equal(reportCardPreviewParams(next, "report-3").has("preview_child"), false);
});

test("all role workspaces use the full-page preview rather than the old hidden print sheet", async () => {
  const files = await Promise.all([
    read("pages/student/StudentReportCardsPage.jsx"),
    read("pages/parent/ParentReportCardsPage.jsx"),
    read("features/academic-admin/ReportCardsWorkspace.jsx"),
  ]);
  for (const [i, role] of ["student", "parent", "admin"].entries()) {
    assert.match(files[i], new RegExp(`useReportCardPreview\\("${role}"`));
    assert.match(files[i], /<ReportCardPreview /);
    assert.doesNotMatch(files[i], /ReportCardPrintSheet|open=\{Boolean\(previewCard\)\}/);
  }
  assert.match(files[2], /Publish official version/);
  assert.match(files[2], /reportCardActionOptions\(card.status, reportActionFlags\(card\)\)/);
  assert.match(await read("features/academic-admin/reportCardActionOptions.js"), /Create editable revision/);
  assert.match(files[2], /Edit principal comment/);
});

test("report detail reads are role-scoped and family previews require published cards", async () => {
  const source = await read("components/shared/useReportCardPreview.js");
  assert.match(source, /getChildReportCard\(childId, cardId, options\)/);
  assert.match(source, /getMyReportCard\(cardId, options\)/);
  assert.match(source, /getAdminReportCard\(cardId, options\)/);
  assert.match(source, /role !== "admin" && String\(card.status\).toLowerCase\(\) !== "published"/);
  assert.match(source, /useAcademicRequestQueue\(requestKey/);
  assert.match(source, /controller.signal.aborted/);
  const hook = await read("hooks/useAcademicRequestQueue.js");
  assert.match(hook, /queue.stop\(\)/);
  const queue = await read("utils/academicRequestQueue.js");
  assert.match(queue, /active\?\.abort\(\)/);
});

test("preview uses a responsive matrix and print-safe continuation tables", async () => {
  const [page, css] = await Promise.all([
    read("components/shared/ReportCardPreview.jsx"),
    read("components/shared/reportCardPreview.css"),
  ]);
  assert.match(page, /report-preview-subject-table overflow-x-auto/);
  assert.match(page, /columns.map/);
  assert.match(page, /cells.map/);
  assert.doesNotMatch(page, />Assessment marks</);
  assert.match(css, /report-preview-marks \{ min-width: 0/);
  assert.match(css, /report-preview-screen-marks \{ display: none/);
  assert.match(css, /thead \{ display: table-header-group; \}/);
  assert.match(css, /tr \{ break-inside: avoid; \}/);
  assert.doesNotMatch(css, /position: absolute/);
});

test("all report roles render their authorized photos alongside a shared identity table", async () => {
  const page = await read("components/shared/ReportCardPreview.jsx");
  assert.match(page, /reportCardIdentity\(card\).map/);
  assert.match(page, /aria-label="Student details"/);
  assert.match(page, /kind="passport".*alt="Student passport photograph"/);
  assert.doesNotMatch(page, /role !== "admin" \? card\?\.student_passport_photo_url/);
});


test("branding row puts logo before school details and passport on the right", async () => {
  const source = await read("components/shared/ReportCardPreview.jsx");
  const headerStart = source.indexOf('className="report-preview-brand-header');
  const header = source.slice(headerStart, source.indexOf("</header>", headerStart));
  const logo = header.indexOf('kind="logo"');
  const title = header.indexOf("card.school_name");
  const passport = header.indexOf('kind="passport"');
  assert.ok(0 <= logo && logo < title && title < passport);
});
test("report preview and print retain the comments without signature fields", async () => {
  const source = await read("components/shared/ReportCardPreview.jsx");
  assert.match(source, /Class teacher comment/);
  assert.match(source, /Principal comment/);
  assert.doesNotMatch(source, /(?:teacher|principal) signature|report-preview-signatures/i);
});

test("opening a report focuses the preview, not the back button", async () => {
  const [preview, backAction] = await Promise.all([
    read("components/shared/ReportCardPreview.jsx"),
    read("components/shared/PageBackAction.jsx"),
  ]);
  assert.match(preview, /preview\.current\?\.focus\(\{ preventScroll: true \}\)/);
  assert.match(preview, /<section ref=\{preview\} tabIndex=\{-1\}/);
  assert.doesNotMatch(preview, /<PageBackAction[^>]*ref=/);
  assert.match(backAction, /focus-visible:ring-2/);
});

test("only an explicit admin confirmation retries a publication with its current ranking token", async () => {
  const { runInNewContext } = await import("node:vm");
  const source = await read("features/academic-admin/ReportCardsWorkspace.jsx");
  const requests = [];
  let review;
  const card = { id: "corrected" };
  const publish = runInNewContext(
    source.slice(source.indexOf("const publish = async"), source.indexOf("const regenerate = async")) + "\npublish",
    {
      reportCardService: {
        async publishReportCard(id, confirmation) {
          requests.push([id, confirmation]);
          if (confirmation === "current") return;
          const data = { conflict_code: "report_rank_confirmation", affected_count: 2,
            rank_confirmation: confirmation ? "current" : "previous" };
          throw Object.assign(new Error("Review required"), { response: { status: 409, data } });
        },
      },
      canActOnReport: () => true,
      setSaving() {},
      setRankReview: (value) => { review = value; },
      showSuccess() {},
      loadCards() {},
      loadOverview() {},
      preview: {},
    },
  );
  await publish(card);
  assert.equal(requests.length, 1);
  assert.equal(review.impact.affected_count, 2);
  await publish(review.card, review.impact.rank_confirmation);
  assert.equal(review.changed, true);
  await publish(review.card, review.impact.rank_confirmation);
  assert.deepEqual(requests, [["corrected", undefined], ["corrected", "previous"], ["corrected", "current"]]);
  assert.equal(review, null);
  for (const page of ["student/StudentReportCardsPage", "parent/ParentReportCardsPage"]) {
    assert.doesNotMatch(await read(`pages/${page}.jsx`), /rankReview|rank_confirmation|publishReportCard/);
  }
});
