import assert from "node:assert/strict";
import test from "node:test";
import { readFile } from "node:fs/promises";
import { positionFloatingMenu, isScrollbarPointer } from "../../src/components/ui/floatingMenuPosition.js";

const viewport = { left: 0, top: 0, width: 375, height: 667 };

test("right-aligned mobile lifecycle menus stay fully inside the left edge", () => {
  const result = positionFloatingMenu({ left: 39, right: 75, top: 100, bottom: 136 }, { width: 224, height: 180 }, viewport, { align: "right" });
  assert.equal(result.left, 8);
  assert.equal(result.width, 224);
  assert.equal(result.top, 144);
});

test("menus clamp at the right edge and flip upward near the bottom", () => {
  const result = positionFloatingMenu({ left: 330, right: 366, top: 580, bottom: 616 }, { width: 224, height: 200 }, viewport);
  assert.equal(result.left, 143);
  assert.equal(result.top, 372);
  assert.ok(result.maxHeight >= 200);
});

test("narrow and keyboard-shrunken visual viewports contain the floating panel", () => {
  const visible = { left: 10, top: 200, width: 180, height: 180 };
  const result = positionFloatingMenu({ left: 20, right: 170, top: 280, bottom: 320 }, { width: 224, height: 300 }, visible);
  assert.equal(result.width, 164);
  assert.equal(result.maxHeight, 164);
  assert.equal(result.left, 18);
  assert.equal(result.top, 208);
});

test("modal scrollbar pointer interactions are not outside clicks", () => {
  const element = { clientLeft: 0, clientTop: 0, clientWidth: 280, clientHeight: 200, scrollWidth: 280, scrollHeight: 500, getBoundingClientRect: () => ({ left: 100, top: 50 }) };
  assert.equal(isScrollbarPointer({ target: element, clientX: 388, clientY: 150 }, element), true);
  assert.equal(isScrollbarPointer({ target: element, clientX: 200, clientY: 150 }, element), false);
  assert.equal(isScrollbarPointer({ target: {}, clientX: 388, clientY: 150 }, element), false);
});

test("shared dropdowns portal outside clipped content and recognize clicks on the portal", async () => {
  const select = await readFile(new URL("../../src/components/ui/SearchableSelect.jsx", import.meta.url), "utf8");
  const dropdown = await readFile(new URL("../../src/components/ui/Dropdown.jsx", import.meta.url), "utf8");
  const hook = await readFile(new URL("../../src/components/ui/useFloatingMenu.js", import.meta.url), "utf8");
  assert.match(select, /createPortal\(/);
  assert.match(select, /panelRef\.current\?\.contains\(event\.target\)/);
  assert.match(select, /event\.stopPropagation\(\)/);
  assert.match(select, /data-modal-popover="true"/);
  assert.match(dropdown, /createPortal\(menu, host\)/);
  assert.match(dropdown, /menuRef\.current\?\.contains\(event\.target\)/);
  assert.match(hook, /closest\('\[data-modal-overlay="true"\]'\)/);
  assert.match(hook, /window\.addEventListener\("scroll", schedule, true\)/);
});

test("floating menus inherit tenant branding without changing viewport coordinates", async () => {
  const hook = await readFile(new URL("../../src/components/ui/useFloatingMenu.js", import.meta.url), "utf8");
  const select = await readFile(new URL("../../src/components/ui/SearchableSelect.jsx", import.meta.url), "utf8");
  const dropdown = await readFile(new URL("../../src/components/ui/Dropdown.jsx", import.meta.url), "utf8");
  assert.match(hook, /closest\('\[data-tenant-branding-scope="true"\]'\)/);
  assert.match(hook, /const nextHost = modal \|\| scope \|\| document\.body/);
  assert.match(hook, /isModalHost \? host\.getBoundingClientRect\(\) : \{ left: 0, top: 0 \}/);
  assert.match(select, /isModalHost \? "absolute" : "fixed"/);
  assert.match(dropdown, /isModalHost \? "absolute z-\[120\]" : "fixed z-\[80\]"/);
});
