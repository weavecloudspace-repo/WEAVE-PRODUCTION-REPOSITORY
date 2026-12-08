import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { join } from "node:path";

function* sourceFiles(root) {
  for (const entry of readdirSync(root, { withFileTypes: true })) {
    const path = join(root, entry.name);
    if (entry.isDirectory()) yield* sourceFiles(path);
    else if (/\.[jt]sx$/.test(entry.name)) yield path;
  }
}

test("ordinary frontend dropdowns do not render a native select or datalist", () => {
  const src = new URL("../../src", import.meta.url);
  const native = [...sourceFiles(src.pathname)].filter((path) =>
    /<(?:select|datalist)(?:\s|>)/.test(readFileSync(path, "utf8")),
  );
  assert.deepEqual(native, []);
});
