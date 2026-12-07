import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = (path) => readFileSync(new URL(`../../src/${path}`, import.meta.url), "utf8");

test("dashboard lazy routes suspend inside the existing branded shell", () => {
  const layout = source("components/layout/DashboardLayout.jsx");
  assert.match(layout, /<TenantBrandingProvider[\s\S]*?<DashboardShellFrame \{\.\.\.pageMeta\}>\s*<Suspense fallback=\{<LoadingState label="Loading dashboard\.\.\." \/>\}>\s*<Outlet \/>/);
});

test("CBT gate, initial ledger and server loads share one visual loading pattern", () => {
  const guard = source("routes/CBTHistoricalAccessRouteGuard.jsx");
  const ledger = source("features/cbt/CBTResultLedgerPage.jsx");
  const servers = source("pages/admin/CBTServersPage.jsx");
  assert.match(guard, /if \(access\.pending\) \{\s*return <LoadingState label="Loading dashboard\.\.\."/);
  assert.match(guard, /if \(access\.error\)[\s\S]*?if \(!access\.allowed\)[\s\S]*?return children/);
  assert.match(servers, /if \(featureGuard\.pending\) return;\s*loadServers\(\)/);
  assert.match(servers, /if \(loading \|\| featureGuard\.pending\) \{\s*return <LoadingState label="Loading dashboard\.\.\."/);
  assert.match(ledger, /if \(!initialLoadComplete\) \{\s*return <LoadingState label="Loading dashboard\.\.\."/);
  assert.match(ledger, /setLoading\(false\);\s*setInitialLoadComplete\(true\)/);
  assert.match(ledger, /Loading ingestion evidence/);
  assert.match(ledger, /Loading score decisions/);
});
