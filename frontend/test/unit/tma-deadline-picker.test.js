import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
const picker = await readFile(new URL("../../src/features/tma/TmaDeadlinePicker.jsx", import.meta.url), "utf8");
const shared = await readFile(new URL("../../src/components/ui/DatePickerField.jsx", import.meta.url), "utf8");
const form = await readFile(new URL("../../src/features/tma/TmaPage.jsx", import.meta.url), "utf8");
test("TMA uses a branded calendar and time dropdown instead of native datetime-local", () => {
 assert.match(form, /<TmaDeadlinePicker/);
 assert.doesNotMatch(form, /type="datetime-local"/);
 assert.match(picker, /label="Submission deadline"/);
 assert.match(shared, /Previous month/);
 assert.match(shared, /Next month/);
 assert.match(shared, /Hour \(24-hour\)/);
 assert.match(shared, /Minute/);
 assert.match(shared, /commitTime/);
 assert.match(picker, /defaultTime="17:00"/);
 assert.match(form, /deadlineTime <= Date.now\(\)/);
});

test("TMA deadline popup escapes scroll clipping without breaking modal interactions", async () => {
 const modal = await readFile(new URL("../../src/components/ui/Modal.jsx", import.meta.url), "utf8");
 const css = await readFile(new URL("../../src/components/ui/date-picker.css", import.meta.url), "utf8");
 assert.match(shared, /createPortal\(/);
 assert.match(shared, /closest\('\[data-modal-overlay="true"\]'\)/);
 assert.match(shared, /positionDatePopover/);
 assert.match(shared, /popover\.current\?\.contains\(event\.target\)/);
 assert.match(shared, /event\.stopPropagation\(\)/);
 assert.match(shared, /visibility: placement \? "visible" : "hidden"/);
 assert.match(modal, /querySelector\("\[data-modal-popover\]"\)/);
 assert.match(css, /\.weave-date-picker\s*\{\s*position:\s*fixed;/);
 assert.match(css, /overflow-y:\s*auto/);
});
