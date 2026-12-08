import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  dashboardStartupMarker,
  isDashboardEntry,
  waitForDashboardStartup,
} from "../../src/components/layout/dashboardStartup.js";

const source = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

function startupHarness(initialPending = true) {
  let pending = initialPending;
  let listen;
  let nextFrame = 0;
  let disconnected = false;
  let readyCount = 0;
  const frames = new Map();
  const surface = {
    querySelector(selector) {
      assert.equal(selector, dashboardStartupMarker);
      return pending ? {} : null;
    },
  };
  const stop = waitForDashboardStartup(surface, () => { readyCount += 1; }, {
    observe(callback) {
      listen = callback;
      return {
        observe(parent, options) {
          assert.equal(parent, surface);
          assert.deepEqual(options, { childList: true, subtree: true });
        },
        disconnect() { disconnected = true; },
      };
    },
    frame(callback) {
      const id = ++nextFrame;
      frames.set(id, callback);
      return id;
    },
    cancelFrame(id) { frames.delete(id); },
  });
  return {
    stop,
    setPending(value) {
      pending = value;
      if (!disconnected) listen();
    },
    tick() {
      const next = [...frames];
      frames.clear();
      next.forEach(([, callback]) => callback());
    },
    get disconnected() { return disconnected; },
    get readyCount() { return readyCount; },
  };
}

test("all dashboard roles opt into one cold-entry loader, but public routes do not", () => {
  for (const role of ["admin", "teacher", "parent", "student", "superadmin"]) {
    assert.equal(isDashboardEntry(`/${role}/dashboard`), true);
  }
  for (const route of ["/", "/login", "/profile", "/administrator/dashboard"]) {
    assert.equal(isDashboardEntry(route), false);
  }
});

test("auth, lazy outlet and page loading handoffs do not reveal the shell between phases", () => {
  const runtime = startupHarness();
  runtime.tick();
  assert.equal(runtime.readyCount, 0);
  for (let phase = 0; phase < 2; phase += 1) {
    runtime.setPending(false);
    runtime.tick();
    assert.equal(runtime.readyCount, 0);
    runtime.setPending(true);
    runtime.tick();
    assert.equal(runtime.readyCount, 0);
  }
  runtime.setPending(false);
  runtime.tick();
  assert.equal(runtime.readyCount, 0);
  runtime.tick();
  assert.equal(runtime.readyCount, 1);
  assert.equal(runtime.disconnected, true);

  // A later in-app navigation or data refresh is not a new cold entry.
  runtime.setPending(true);
  runtime.tick();
  runtime.setPending(false);
  runtime.tick();
  runtime.tick();
  assert.equal(runtime.readyCount, 1);
});

test("a ready, redirected or error screen without a marker releases the overlay", () => {
  const runtime = startupHarness(false);
  runtime.tick();
  runtime.tick();
  assert.equal(runtime.readyCount, 1);
});

test("unmount cancels the scheduled callback and disconnects the observer", () => {
  const runtime = startupHarness(false);
  runtime.tick();
  runtime.stop();
  runtime.tick();
  assert.equal(runtime.readyCount, 0);
  assert.equal(runtime.disconnected, true);
});

test("shared auth and router fallbacks use the persistent accessible overlay", () => {
  const router = source("routes/index.jsx");
  const auth = source("routes/ProtectedRoute.jsx");
  const layout = source("components/layout/DashboardLayout.jsx");
  const boundary = source("components/layout/DashboardStartupBoundary.jsx");
  const loading = source("components/shared/LoadingState.jsx");
  assert.match(router, /<DashboardStartupBoundary>\s*<Suspense fallback=\{<LoadingState label="Loading workspace\.\.\." startup \/>\}>/);
  assert.match(auth, /<LoadingState label="Loading dashboard\.\.\." startup \/>/);
  assert.match(layout, /<TenantBrandingProvider[\s\S]*?<DashboardShellFrame \{\.\.\.pageMeta\}>\s*<Suspense fallback=\{<LoadingState label="Loading dashboard\.\.\." startup \/>\}>\s*<Outlet \/>/);
  assert.match(boundary, /inert=\{pending \|\| undefined\}/);
  assert.match(boundary, /fixed inset-0[\s\S]*?<LoadingState label="Loading dashboard\.\.\." \/>/);
  assert.match(loading, /if \(startup && dashboardStarting\) return <span hidden data-dashboard-startup-pending="" \/>/);
  assert.match(loading, /role="status"/);
});

test("CBT cold checks share startup while the ledger's inline loaders remain independent", () => {
  const guard = source("routes/CBTHistoricalAccessRouteGuard.jsx");
  const ledger = source("features/cbt/CBTResultLedgerPage.jsx");
  const servers = source("pages/admin/CBTServersPage.jsx");
  assert.match(guard, /if \(access\.pending\) \{\s*return <LoadingState label="Loading dashboard\.\.\." startup \/>/);
  assert.match(guard, /if \(access\.error\)[\s\S]*?if \(!access\.allowed\)[\s\S]*?return children/);
  assert.match(servers, /if \(featureGuard\.pending\) return;\s*loadServers\(\)/);
  assert.match(servers, /if \(loading \|\| featureGuard\.pending\) \{\s*return <LoadingState label="Loading dashboard\.\.\." startup \/>/);
  assert.match(ledger, /if \(!initialLoadComplete\) \{\s*return <LoadingState label="Loading dashboard\.\.\." startup \/>/);
  assert.match(ledger, /setLoading\(false\);\s*setInitialLoadComplete\(true\)/);
  assert.match(ledger, /<LoadingState label="Loading ingestion evidence\.\.\." \/>/);
  assert.match(ledger, /<LoadingState label="Loading score decisions\.\.\." \/>/);
});

test("each role dashboard and the Broadsheet mark their cold entry without hiding inline readiness", () => {
  for (const path of [
    "pages/admin/AdminDashboardPage.jsx",
    "pages/teacher/TeacherDashboardPage.jsx",
    "pages/teacher/TeacherStudentCommentsPage.jsx",
    "pages/parent/ParentDashboardPage.jsx",
    "pages/student/StudentDashboardPage.jsx",
    "pages/superadmin/SuperadminDashboardPage.jsx",
  ]) {
    assert.match(source(path), /<LoadingState label="[^"]+" startup \/>/, path);
  }
  assert.match(source("pages/teacher/TeacherStudentCommentsPage.jsx"), /<LoadingState label="Resolving academic readiness\.\.\." \/>/);
  assert.match(source("pages/teacher/ResultsPage.jsx"), /<LoadingState label="Loading student scores\.\.\." \/>/);
  assert.match(source("pages/parent/ParentResultsPage.jsx"), /<LoadingState label="Loading subject results\.\.\." \/>/);
});
