import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";
import { isEmptyResultJob, jobProgress, jobStatusLabel, reportGenerationCounts } from "../../src/features/academic-jobs/jobDisplay.js";

const source = await readFile(new URL("../../src/features/academic-jobs/JobProgress.jsx", import.meta.url), "utf8");
const snippet = source.slice(source.indexOf("export function JobStatus")).replace("export function ", "function ").replace("export default function ", "function ");
const { code } = await transformWithOxc(snippet, "JobProgress.jsx", { jsx: { runtime: "classic" } });
const JobProgress = runInNewContext(`${code}\nJobProgress`, { React, isEmptyResultJob, jobProgress, jobStatusLabel, reportGenerationCounts });
const render = (job) => renderToStaticMarkup(React.createElement(JobProgress, { job }));

test("running job displays accessible determinate progress", () => {
  const html = render({ status: "running", total: 36, processed: 23, skipped: 1 });
  assert.match(html, /role="progressbar"/);
  assert.match(html, /aria-valuemax="36"/);
  assert.match(html, /aria-valuenow="24"/);
  assert.match(html, /24 of 36 processed/);
});

test("queued and unknown-total running states do not show made-up percentages", () => {
  assert.doesNotMatch(render({ status: "queued", total: 36 }), /role="progressbar"/);
  const html = render({ status: "running", total: null, processed: 3 });
  assert.match(html, /role="progressbar"/);
  assert.doesNotMatch(html, /aria-valuenow|width:/);
  assert.match(html, /Processing/);
});


test("a completed transition that found no targets is shown as no work", () => {
  const job = { kind: "result.transition", status: "completed", total: 0 };
  assert.equal(jobStatusLabel(job), "No eligible results");
  assert.match(render(job), /No results changed/);
  assert.doesNotMatch(render(job), /0 processed/);
  assert.match(render({ ...job, status: "queued", targets_pending: true }), /Checks eligible results/);
});


const ringSource = await readFile(new URL("../../src/features/academic-jobs/JobsRingButtonContent.jsx", import.meta.url), "utf8");
const { code: ringCode } = await transformWithOxc(
  ringSource.slice(ringSource.indexOf("export default")).replace("export default ", ""),
  "JobsRingButtonContent.jsx", { jsx: { runtime: "classic" } },
);
const Ring = runInNewContext(`${ringCode}\nJobsRingButtonContent`, { React, Layers: () => null });

test("the running highlight stays on the unfinished ring without changing progress", () => {
  const progress = { total: 5, completed: 3, attention: 1, remaining: 1 };
  const renderRing = (running) => renderToStaticMarkup(React.createElement(Ring, { progress, running, active: 1 }));
  assert.doesNotMatch(renderRing(false), /data-job-ring-sweep/);
  assert.match(renderRing(true), /data-job-ring-sweep/);
  assert.match(renderRing(true), /stroke-dasharray="60 100"/);
  assert.match(renderRing(true), /--job-ring-sweep-from:-80;--job-ring-sweep-to:-92/);
  assert.doesNotMatch(renderToStaticMarkup(React.createElement(Ring, {
    progress: { total: 1, completed: 1, attention: 0, remaining: 0 }, running: true,
  })), /data-job-ring-sweep/);
});


test("running bulk report job retains progress and names draft outcome types", () => {
  const html = render({ kind: "report.generate", status: "running", total: 8, processed: 4, refreshed: 2, skipped: 1 });
  assert.match(html, /5 of 8 processed/);
  assert.match(html, /2 created · 2 refreshed · 1 skipped/);
});
