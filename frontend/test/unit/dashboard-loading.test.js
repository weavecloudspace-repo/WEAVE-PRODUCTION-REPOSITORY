import assert from "node:assert/strict";
import test from "node:test";

import {
  createDashboardStartupCoordinator,
  DASHBOARD_STARTUP_DEADLINE_MS,
  getStartupBrandingTenantId,
  isDashboardEntry,
} from "../../src/components/layout/dashboardStartup.js";

test("cold entry applies to each dashboard role and not to public pages", () => {
  for (const role of ["admin", "teacher", "parent", "student", "superadmin"]) {
    assert.equal(isDashboardEntry(`/${role}/dashboard`), true);
  }
  for (const route of ["/", "/login", "/profile", "/administrator/dashboard"]) {
    assert.equal(isDashboardEntry(route), false);
  }
});

test("auth and lazy/data claims hand off before the committed snapshot releases startup", () => {
  const startup = createDashboardStartupCoordinator(true);
  const auth = startup.acquire();
  startup.commit();
  assert.equal(startup.getSnapshot().active, true);

  auth();
  const routeChunk = startup.acquire();
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: true, timedOut: false });

  routeChunk();
  const entitlement = startup.acquire();
  const initialData = startup.acquire();
  startup.commit();
  assert.equal(startup.getSnapshot().active, true);
  entitlement();
  startup.commit();
  assert.equal(startup.getSnapshot().active, true);

  initialData();
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: false, timedOut: false });
  assert.equal(startup.acquire(), undefined);
});

test("StrictMode-style setup and cleanup replay cannot leak or release another claim", () => {
  const startup = createDashboardStartupCoordinator(true);
  const first = startup.acquire();
  first();
  const replay = startup.acquire();
  first(); // A stale release cannot delete the newly mounted claim.
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: true, timedOut: false });
  replay();
  replay();
  startup.commit();
  assert.equal(startup.getSnapshot().active, false);
});

test("route redirects keep startup held until the destination has rendered", () => {
  const startup = createDashboardStartupCoordinator(true);
  const auth = startup.acquire();
  auth();
  const redirect = startup.acquire();
  startup.commit();
  assert.equal(startup.getSnapshot().active, true);

  redirect();
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: false, timedOut: false });
});

test("a network deadline changes the overlay to recovery without releasing protected content", () => {
  assert.equal(DASHBOARD_STARTUP_DEADLINE_MS, 60_000);
  const startup = createDashboardStartupCoordinator(true);
  const request = startup.acquire();
  startup.deadlineExpired();
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: true, timedOut: true });
  request();
  startup.commit();
  assert.deepEqual(startup.getSnapshot(), { active: false, timedOut: false });
});

test("fast terminal completion does not have a minimum duration or later timeout", () => {
  const startup = createDashboardStartupCoordinator(true);
  startup.commit();
  const ready = startup.getSnapshot();
  assert.equal(ready.active, false);
  startup.deadlineExpired();
  assert.equal(startup.getSnapshot(), ready);
});

test("public entry cannot restart startup on later client-side navigation", () => {
  const startup = createDashboardStartupCoordinator(false);
  assert.equal(startup.acquire(), undefined);
  assert.deepEqual(startup.getSnapshot(), { active: false, timedOut: false });
});

test("startup branding is scoped to the matching role and selected tenant", () => {
  const user = { role: "TEACHER", tenant_id: "school-a" };
  assert.equal(getStartupBrandingTenantId("/teacher/dashboard", user), "school-a");
  assert.equal(getStartupBrandingTenantId("/teacher/schools", user), "");
  assert.equal(getStartupBrandingTenantId("/admin/dashboard", user), "");
  assert.equal(getStartupBrandingTenantId("/superadmin/dashboard", { role: "superadmin", tenant_id: "school-a" }), "");
  assert.equal(getStartupBrandingTenantId("/student/dashboard", { role: "student" }), "");
  assert.equal(getStartupBrandingTenantId("/admin/dashboard", { actor_type: "tenant_admin", tenant: { id: "school-b" } }), "school-b");
});

test("external-store notifications are cancellable and snapshot identities are stable", () => {
  const startup = createDashboardStartupCoordinator(true);
  const initial = startup.getSnapshot();
  assert.equal(startup.getSnapshot(), initial);
  let notifications = 0;
  const unsubscribe = startup.subscribe(() => { notifications += 1; });
  const pending = startup.acquire();
  const overlapping = startup.acquire();
  assert.equal(startup.getSnapshot(), initial);
  assert.equal(notifications, 0);
  pending();
  assert.equal(notifications, 0);
  overlapping();
  assert.notEqual(startup.getSnapshot(), initial);
  assert.equal(notifications, 1);
  unsubscribe();
  startup.commit();
  assert.equal(notifications, 1);
});
