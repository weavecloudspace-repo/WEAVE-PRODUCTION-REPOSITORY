import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { runInNewContext } from "node:vm";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";
import { buildAssessmentMatrix, formatAssessmentCell } from "../../src/utils/assessmentMatrix.js";

const source = await readFile(
  new URL("../../src/components/shared/AssessmentResultTable.jsx", import.meta.url),
  "utf8",
);
const { code } = await transformWithOxc(
  source.slice(source.indexOf("function AssessmentResultTable(")),
  "AssessmentResultTable.jsx",
  { jsx: { runtime: "classic" } },
);
const AssessmentResultTable = runInNewContext(`${code}\nAssessmentResultTable`, {
  React, buildAssessmentMatrix, formatAssessmentCell,
});

test("assessment columns stay aligned, including when some subjects lack a mark or component", () => {
  const html = renderToStaticMarkup(React.createElement(AssessmentResultTable, {
    caption: "Results by assessment",
    lines: [
      { id: "math", subject_name: "Mathematics", total: 0, components: [
        { name: "Exam", score: null, maximum_score: 60, position: 2 },
        { name: "CA 1", score: 0, maximum_score: 20, position: 1 },
      ] },
      { id: "english", subject_name: "English", total: 42, components: [
        { name: "Exam", score: 42, maximum_score: 60, position: 2 },
      ] },
    ],
    trailingColumns: [{ label: "Total", render: (line) => line.total }],
  }));
  const [headers, math, english] = Array.from(html.matchAll(/<tr[^>]*>(.*?)<\/tr>/gs), (match) => match[1]);
  assert.match(headers, />Subject<.*>CA 1<.*>Exam<.*>Total</s);
  assert.match(math, /scope="row"[^>]*>Mathematics<.*>0\/20<.*>—<.*>0</s);
  assert.match(english, /scope="row"[^>]*>English<.*aria-label="Not recorded">—<.*>42\/60<.*>42</s);
  assert.match(html, /class="[^"]*overflow-x-auto[^"]*"[^>]*tabindex="0"[^>]*role="region"/);
});
