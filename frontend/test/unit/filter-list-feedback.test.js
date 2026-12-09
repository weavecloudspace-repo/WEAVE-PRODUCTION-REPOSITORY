import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

test("pending list announces the update outside the inert previous rows", async () => {
  const vite = await createServer({
    configFile: false,
    optimizeDeps: { noDiscovery: true, include: [] },
    esbuild: { jsx: "automatic" },
    server: { middlewareMode: true, ws: false, watch: null },
    appType: "custom",
  });
  try {
    const { default: Feedback } = await vite.ssrLoadModule("/src/components/shared/FilterListFeedback.jsx");
    const previousRows = createElement("button", null, "Edit previous row");
    const pending = renderToStaticMarkup(createElement(Feedback, {
      updating: true,
      label: "Updating report cards…",
    }, previousRows));
    assert.match(pending, /role="status"[^>]*>.*Updating report cards…/);
    assert.match(pending, /aria-busy="true" inert=""[^>]*><button>Edit previous row<\/button>/);
    assert.ok(pending.indexOf('role="status"') < pending.indexOf('inert=""'));
    const ready = renderToStaticMarkup(createElement(Feedback, { label: "Updating report cards…" }, previousRows));
    assert.doesNotMatch(ready, /inert=|aria-busy|role="status"|Updating report cards/);
    assert.match(ready, /Edit previous row/);
  } finally {
    await vite.close();
  }
});
