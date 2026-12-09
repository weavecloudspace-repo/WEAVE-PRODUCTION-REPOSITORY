"""Opt-in Chromium regression tests for Weave dashboard startup on loopback only."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import Error, expect, sync_playwright

FRONTEND = Path(__file__).resolve().parents[2]
OVERLAY = "[data-dashboard-startup-overlay]"
ROLES = ("admin", "teacher", "student", "parent", "superadmin")
TEST_ID = "00000000-0000-4000-8000-000000000001"
TENANT_ID = "00000000-0000-4000-8000-000000000002"
FIXTURE = "/test/browser/fixtures/dashboard-startup.html"

# Observes real painted frame geometry and overlay node identity, not source text.
INIT = """({token, actor, brand, phone}) => {
  if (!sessionStorage.getItem("weave-startup-test-seeded")) {
    sessionStorage.setItem("weave-startup-test-seeded", "1");
    sessionStorage.setItem("access_token", token);
    sessionStorage.setItem("auth_user", JSON.stringify(actor));
    sessionStorage.setItem("auth_role", actor.role);
  }
  localStorage.setItem("weave-branding:" + actor.tenant_id, JSON.stringify(brand));
  localStorage.setItem("theme", phone ? "dark" : "light");
  if (phone) {
    const match = matchMedia.bind(window);
    window.matchMedia = query => query === "(display-mode: standalone)"
      ? Object.assign(new EventTarget(), {matches: true, media: query}) : match(query);
  }
  const ids = new WeakMap();
  let id = 0, previous = "";
  window.weaveStartupTrace = [];
  function paint() {
    const overlay = document.querySelector("[data-dashboard-startup-overlay]");
    const visible = node => node.getClientRects().length && getComputedStyle(node).visibility !== "hidden";
    const active = overlay && visible(overlay);
    if (active && !ids.has(overlay)) ids.set(overlay, ++id);
    const allStatuses = [...document.querySelectorAll('[role="status"][aria-label]')].filter(visible);
    const statuses = active ? allStatuses.filter(e => overlay.contains(e)) : [];
    const rect = statuses[0]?.querySelector("span")?.getBoundingClientRect();
    const row = {
      id: active ? ids.get(overlay) : 0, count: statuses.length,
      outside: active ? allStatuses.filter(e => !overlay.contains(e) && !e.closest("[inert]")).length : 0,
      centered: rect
        ? Math.abs(rect.x + rect.width / 2 - innerWidth / 2) <= 2 &&
          Math.abs(rect.y + rect.height / 2 - innerHeight / 2) <= 2
        : null,
      legacySplash: Boolean(document.querySelector(".mobile-startup-screen")),
      headingOutside: active && [...document.querySelectorAll("main h1, main h2")]
        .some(e => visible(e) && !overlay.contains(e) && !e.closest("[inert]")),
    };
    const value = JSON.stringify(row);
    if (value !== previous) { window.weaveStartupTrace.push(row); previous = value; }
    requestAnimationFrame(paint);
  }
  requestAnimationFrame(paint);
}"""


def jwt(role, *, expired=False, account_scope=False):
    claims = dict(
        sub=TEST_ID, sid="fixture-session", role=role, exp=int(time.time()) + (-30 if expired else 3600),
        actor_type=f"{role}_account" if account_scope else ("tenant_admin" if role == "admin" else role),
        tenant_id=None if role == "superadmin" or account_scope else TENANT_ID,
    )
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"fixture.{encoded}.fixture", claims


def mock_brand(tenant):
    source = (FRONTEND / "src/features/tenant-branding/tenantBranding.js").read_text()
    token_registry = re.search(r"TENANT_BRANDING_TOKEN_KEYS = Object.freeze\(\[(.*?)\]\)", source, re.S)
    assert token_registry, "Update test branding fixture after changing the token registry"
    keys = re.findall(r'"(--color-[^"]+)"', token_registry.group(1))
    return dict(
        tenant_id=tenant, token_schema_version=4, theme_version=7, is_enabled=True, is_default_theme=False,
        light_tokens=dict.fromkeys(keys, "145 35 61"), dark_tokens=dict.fromkeys(keys, "37 193 121"),
    )


def fixture_context(browser, base, role="admin", *, phone=False, expired=False,
                    refresh_status=200, account_scope=False, foreign_brand=False, directory=False, reports=False):
    ctx = browser.new_context(
        base_url=base, service_workers="block", is_mobile=phone, has_touch=phone,
        viewport={"width": 390, "height": 844} if phone else {"width": 1280, "height": 800},
        reduced_motion="reduce" if phone else "no-preference",
        color_scheme="dark" if phone else "light",
    )
    token, claims = jwt(role, expired=expired, account_scope=account_scope)
    actor = dict(id=TEST_ID, email="actor@example.invalid", first_name="Test",
                 school_name="Synthetic school", legal_compliance_required=False, **claims)
    brand = mock_brand(TEST_ID if foreign_brand else TENANT_ID)
    args = dict(token=token, actor=actor, brand=brand, phone=phone)
    ctx.add_init_script(f"({INIT})({json.dumps(args)})")
    requests = []

    def intercept(route):
        target = urlparse(route.request.url)
        if target.netloc != urlparse(base).netloc:
            route.abort()
            return
        if not target.path.startswith("/api/v1/"):
            route.continue_()
            return
        path = target.path.removeprefix("/api/v1")
        requests.append((route.request.method, path))
        code = 200
        if path == "/auth/refresh":
            code = refresh_status
            body = {"access_token": jwt(role)[0]} if code == 200 else {"detail": "Synthetic refresh rejection"}
        elif path == "/auth/me/session":
            body = {**actor, "user": actor}
        elif path == "/runtime-config":
            body = {"features": dict(attendance=True, messaging=True, simulations=True)}
        elif role == "teacher" and path == "/classes":
            body = {"items": [{"id": TEST_ID, "name": "Synthetic Class", "status": "ACTIVE"}], "total": 1}
        elif reports and path == "/tenant-admin/academics/sessions":
            body = {"items": [{"id": TEST_ID, "name": "Fixture Session", "is_current": True, "status": "open"}], "total": 1}
        elif reports and path == "/tenant-admin/academics/terms":
            closed = parse_qs(target.query).get("status") == ["closed"]
            items = [] if closed else [dict(id=TEST_ID, academic_session_id=TEST_ID,
                                          name="Fixture Term", is_current=True, status="open")]
            body = {"items": items, "total": len(items)}
        elif reports and path == "/classes":
            body = {"items": [{"id": TEST_ID, "display_name": "Synthetic Class", "status": "active"}], "total": 1}
        elif reports and path == "/teachers/memberships":
            body = {"items": [{"id": TEST_ID, "first_name": "Teacher", "last_name": "Fixture", "status": "active"}],
                    "total": 1}
        elif reports and path == "/tenant-admin/academics/teacher-assignments":
            time.sleep(0.45)
            body = {"items": [{"id": TEST_ID, "class_id": TEST_ID, "subject_name": "Fixture Subject",
                               "teacher_name": "Teacher Fixture", "status": "current"}], "total": 1}
        elif reports and path == "/tenant-admin/academic/comment-templates":
            body = {"items": [], "total": 0}
        elif reports and path == "/tenant-admin/academic/report-cards/overview":
            body = {"items": [], "total": 0}
        elif reports and path == "/tenant-admin/academic/report-cards":
            time.sleep(0.45)
            body = {"items": [{"id": TEST_ID, "student_id": TEST_ID, "student_name": "Report Fixture Student",
                               "admission_number": "TEST001", "status": "draft", "version": 1}],
                    "total": 1}
        elif directory and path == "/tenant-admin/students":
            # Keep the initial data request outstanding across real rendered frames.
            time.sleep(0.45)
            query = parse_qs(target.query)
            row_name = "Filtered" if query.get("search") else (
                "SecondPage" if query.get("skip", ["0"])[0] != "0" else "FirstPage"
            )
            row = dict(id=TEST_ID, first_name=row_name, last_name="Fixture",
                       admission_number="TEST001", status="active")
            body = {"items": [row], "total": 25 if not query.get("search") else 1}
        elif directory and path in ("/academic-levels", "/classes",
                "/tenant-admin/academics/sessions", "/tenant-admin/academics/terms"):
            body = {"items": [], "total": 0}
        elif path.startswith("/tenants/") and path.endswith("/branding"):
            body = mock_brand(TENANT_ID)
        elif path.startswith("/tenants/"):
            body = {"id": TENANT_ID, "school_name": "Synthetic school"}
        elif "entitlement" in path:
            body = {"plan_code": "ENTERPRISE", "subscription_status": "ACTIVE", "features": {}, "usage": {}}
        elif path.startswith("/subscriptions/"):
            body = {"plan_code": "ENTERPRISE", "status": "ACTIVE", "items": []}
        elif "legal" in path:
            body = {"required": False, "needs_acceptance": False, "accepted": True}
        else:
            # Real app matrix tests visible terminal/error states, not invented API success payloads.
            code, body = 503, {"detail": "Synthetic test: initial data unavailable"}
        route.fulfill(status=code, content_type="application/json", body=json.dumps(body))

    ctx.route("**/*", intercept)
    return ctx, requests


def overlay_node(page, previous=None):
    overlay = page.locator(OVERLAY)
    expect(overlay).to_have_count(1)
    expect(overlay).to_be_visible()
    expect(overlay.get_by_role("status")).to_have_count(1)
    if previous is not None:
        assert overlay.evaluate("(node, prior) => node === prior", previous), "Startup layer remounted"
    return overlay.element_handle()


def trace_ok(page):
    trace = page.evaluate("window.weaveStartupTrace") or []
    active = [row for row in trace if row["id"]]
    assert active, "No visible startup overlay observed"
    assert len({phase["id"] for phase in active}) == 1, "Fullscreen startup started again"
    assert all(r["count"] == 1 and r["centered"] and not r["headingOutside"] and not r["outside"] for r in active), trace


def change(page, key, value):
    page.evaluate("([key, value]) => window.weaveBootTest.set(key,value)", [key, value])


def release_code(page):
    page.evaluate("window.weaveBootTest.resolveCode()")


def fixture_start(ctx, *, phone=False, clock=False):
    page = ctx.new_page()
    if clock:
        page.clock.install()
    page.goto(FIXTURE + ("?dark" if phone else ""))
    return page, overlay_node(page)


def phase_flow(browser, base, phone):
    ctx, _ = fixture_context(browser, base, phone=phone)
    with ctx:
        page, original = fixture_start(ctx, phone=phone)
        spinner = page.locator(OVERLAY).get_by_role("status").locator("span").first
        expected_primary = "37 193 121" if phone else "145 35 61"
        primary = page.locator(OVERLAY).evaluate('el => getComputedStyle(el).getPropertyValue("--color-primary").trim()')
        assert primary == expected_primary, f"Incorrect validated branding: {primary}"
        if phone:
            assert spinner.evaluate("el => getComputedStyle(el).animationName") == "none"
        portal = page.get_by_text("Portal action", exact=True)
        assert not portal.evaluate("""el => {
          const r=el.getBoundingClientRect();
          return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));
        }"""), "Portaled content can receive pointer input during startup"
        page.keyboard.press("Tab")
        assert not portal.evaluate("el => el === document.activeElement")
        # Actual waits intentionally keep each fixture phase pending across frames.
        for action in [
            lambda: None,
            lambda: change(page, "session", "ready"),
            lambda: change(page, "access", "ready"),
            lambda: release_code(page),
            lambda: change(page, "records", "ready"),
        ]:
            action()
            page.wait_for_timeout(170)
            overlay_node(page, original)
        change(page, "summary", "cancelled" if phone else "ready")
        expect(page.get_by_role("heading", name="Fixture dashboard ready")).to_be_visible()
        expect(page.locator(OVERLAY)).to_have_count(0)
        portal.click()
        expect(page.get_by_text("Portal action worked")).to_be_visible()
        page.get_by_role("button", name="Open another page").click()
        page.get_by_role("button", name="Refresh section").click()
        expect(page.get_by_role("status", name="Refreshing fixture section")).to_be_visible()
        expect(page.locator(OVERLAY)).to_have_count(0)
        trace_ok(page)


def terminal_paths(browser, base):
    for case, terminal in [
        ("session", "Fixture session restoration failed"),
        ("access", "Fixture login"),
        ("data", "Fixture data failed"),
    ]:
        ctx, _ = fixture_context(browser, base)
        with ctx:
            page, original = fixture_start(ctx)
            if case == "session":
                change(page, "session", "error")
            else:
                change(page, "session", "ready")
                overlay_node(page, original)
                change(page, "access", "denied" if case == "access" else "ready")
                if case == "data":
                    release_code(page)
                    change(page, "records", "error")
                    change(page, "summary", "ready")
            expect(page.get_by_role("heading", name=terminal)).to_be_visible()
            expect(page.locator(OVERLAY)).to_have_count(0)
            if case == "data":
                page.get_by_role("button", name="Retry data").click()
                expect(page.get_by_role("heading", name="Fixture dashboard ready")).to_be_visible()
            trace_ok(page)


def deadline(browser, base):
    ctx, _ = fixture_context(browser, base, foreign_brand=True)
    with ctx:
        page, original = fixture_start(ctx, clock=True)
        primary = page.locator(OVERLAY).evaluate('el => getComputedStyle(el).getPropertyValue("--color-primary").trim()')
        assert primary not in ("145 35 61", "37 193 121"), "Mismatched tenant's cached branding leaked"
        page.clock.fast_forward(61000)
        expect(page.get_by_role("alert")).to_be_visible()
        expect(page.get_by_role("button", name="Retry loading dashboard")).to_be_visible()
        assert page.locator(OVERLAY).evaluate("(el, prior) => el === prior", original)
        change(page, "session", "ready")
        change(page, "access", "ready")
        release_code(page)
        change(page, "records", "ready")
        change(page, "summary", "ready")
        expect(page.get_by_role("heading", name="Fixture dashboard ready")).to_be_visible()
        expect(page.locator(OVERLAY)).to_have_count(0)


def settled(page, timeout=15000):
    page.wait_for_function("""() => !document.querySelector('[data-dashboard-startup-overlay]') &&
        [...document.querySelectorAll('#root main, #root h1, #root h2, #root [role="main"]')]
          .some(e => e.getClientRects().length && !e.closest("[inert]"))""", timeout=timeout)


def session_paths(browser, base):
    for code in (200, 401, 403):
        ctx, requests = fixture_context(browser, base, expired=True, refresh_status=code)
        with ctx:
            page = ctx.new_page()
            page.goto("/admin/dashboard", wait_until="domcontentloaded")
            settled(page)
            assert ("POST", "/auth/refresh") in requests
            if code == 200:
                assert urlparse(page.url).path == "/admin/dashboard"
                assert ("GET", "/auth/me/session") in requests
            elif code == 401:
                assert urlparse(page.url).path == "/login"
            else:
                expect(page.get_by_role("heading", name="Unable to restore your session")).to_be_visible()
    for role, path, redirect, account in [
        ("student", "/admin/dashboard", "/student/dashboard", False),
        ("teacher", "/teacher/dashboard", "/teacher/schools", True),
    ]:
        ctx, _ = fixture_context(browser, base, role, account_scope=account)
        with ctx:
            page = ctx.new_page()
            page.goto(path, wait_until="domcontentloaded")
            settled(page)
            assert urlparse(page.url).path == redirect, page.url


def directory_flow(browser, base):
    ctx, _ = fixture_context(browser, base, directory=True)
    with ctx:
        page = ctx.new_page()
        page.goto("/admin/students", wait_until="domcontentloaded")
        expect(page.get_by_text("FirstPage Fixture", exact=True).filter(visible=True)).to_be_visible(timeout=12000)
        expect(page.locator(OVERLAY)).to_have_count(0)
        trace_ok(page)
        page.get_by_role("button", name="Next", exact=True).click()
        expect(page.get_by_text("SecondPage Fixture", exact=True).filter(visible=True)).to_be_visible(timeout=8000)
        expect(page.locator(OVERLAY)).to_have_count(0)
        page.get_by_placeholder("Name or admission number").fill("fixture")
        expect(page.get_by_text("Filtered Fixture", exact=True).filter(visible=True)).to_be_visible(timeout=8000)
        expect(page.locator(OVERLAY)).to_have_count(0)
        trace_ok(page)


def reports_success(browser, base):
    ctx, seen = fixture_context(browser, base, reports=True)
    with ctx:
        page = ctx.new_page()
        page.goto("/admin/academic/report-cards", wait_until="domcontentloaded")
        for reload in (False, True):
            if reload:
                page.reload(wait_until="domcontentloaded")
            expect(page.get_by_role("heading", name="Report cards (1)", exact=True)).to_be_visible(timeout=12000)
            expect(page.get_by_role("button", name="Report Fixture Student", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Something went wrong", exact=True)).not_to_be_visible()
            expect(page.locator(OVERLAY)).to_have_count(0)
            trace_ok(page)
        assert seen.count(("GET", "/tenant-admin/academic/report-cards")) >= 2
        page.goto("/admin/academic/assignments", wait_until="domcontentloaded")
        for reload in (False, True):
            if reload:
                page.reload(wait_until="domcontentloaded")
            expect(page.get_by_role("heading", name="Teacher assignments (1)", exact=True)).to_be_visible(timeout=12000)
            expect(page.get_by_role("button", name="Fixture Subject", exact=True)).to_be_visible()
            expect(page.get_by_role("heading", name="Something went wrong", exact=True)).not_to_be_visible()
            expect(page.locator(OVERLAY)).to_have_count(0)
            trace_ok(page)
        assert seen.count(("GET", "/tenant-admin/academics/teacher-assignments")) >= 2


def full_app_mobile(browser, base):
    for path in ("/admin/dashboard", "/admin/settings", "/admin/academic/report-cards"):
        ctx, _ = fixture_context(browser, base, phone=True)
        with ctx:
            page = ctx.new_page()
            page.goto(path, wait_until="domcontentloaded")
            settled(page)
            assert page.evaluate("document.documentElement.dataset.standalonePwa") == "true"
            trace = page.evaluate("window.weaveStartupTrace")
            assert not any(row["legacySplash"] for row in trace), f"Legacy mobile frontend splash overlapped startup: {path}"
            if any(row["id"] for row in trace):
                trace_ok(page)


def registered_routes():
    workflow = (FRONTEND / "src/features/academic-admin/academicWorkflowConfig.js").read_text()
    config = workflow.split("export const academicWorkflowConfig = {", 1)[1].split("\n};", 1)[0]
    names = [a or b for a, b in re.findall(r'^  (?:"([^"]+)"|([a-z]+)):\s*\{', config, re.M)]
    for role in ROLES:
        source = (FRONTEND / f"src/routes/{role}Routes.jsx").read_text()
        for registered in sorted(set(re.findall(r'\bpath\s*=\s*"([^"]+)"', source))):
            if not (registered.startswith(f"/{role}/") or registered == "/billing/subscription/verify"):
                raise AssertionError(f"Unhandled dashboard declaration: {registered}")
            if ":workflow" in registered:
                for name in names:
                    yield role, registered.replace(":workflow", name), registered
            else:
                params = {"role": "teacher", "step": "upload", "resultKey": "missing-fixture"}
                sample = re.sub(r":(\w+)", lambda m: params.get(m.group(1), TEST_ID), registered)
                yield role, sample, registered


def matrix(browser, base, filter_role, timeout):
    failed, rendered, redirected = [], [], []
    for role, path, _ in registered_routes():
        if filter_role and role != filter_role:
            continue
        ctx, _ = fixture_context(browser, base, role)
        with ctx:
            page = ctx.new_page()
            try:
                page.goto(path, wait_until="domcontentloaded")
                settled(page, timeout)
                assert not page.get_by_role("heading", name="Something went wrong", exact=True).is_visible(), "Unexpected global error boundary"
                result = urlparse(page.url).path
                if result != path:
                    redirected.append((role, path, result))
                    print("REDIRECT", role, path, "→", result, flush=True)
                    continue
                page.reload(wait_until="domcontentloaded")
                settled(page, timeout)
                assert not page.get_by_role("heading", name="Something went wrong", exact=True).is_visible(), "Unexpected global error boundary"
                result = urlparse(page.url).path
                if result != path:
                    redirected.append((role, path, result))
                    print("RELOAD REDIRECT", role, path, "→", result, flush=True)
                else:
                    failures = page.evaluate("""() => {
                      const out = window.weaveStartupTrace.filter(r => r.id);
                      return out.length && (
                        new Set(out.map(r => r.id)).size !== 1 ||
                        out.some(r => r.count !== 1 || !r.centered || r.outside || r.headingOutside));
                    }""")
                    assert not failures, "Multiple, displaced or escaping startup announcements"
                    rendered.append((role, path))
                    print("SETTLED", role, path, flush=True)
            except (AssertionError, Error) as issue:
                failed.append((role, path, str(issue).splitlines()[0]))
                print("FAIL", *failed[-1], flush=True)
    print(f"Route smoke: {len(rendered)} settled in place, {len(redirected)} redirects, {len(failed)} failed.")
    assert not failed, "At least one mocked cold route did not reach a verifiable terminal page"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", default="http://127.0.0.1:4177")
    p.add_argument("--scenario", choices=["lifecycle", "sessions", "directory", "reports", "mobile-app", "matrix", "all"], default="lifecycle")
    p.add_argument("--role", choices=ROLES)
    p.add_argument("--timeout-ms", type=int, default=15000)
    p.add_argument("--list-routes", action="store_true")
    args = p.parse_args()
    if args.list_routes:
        for case in registered_routes():
            print(*case)
        return
    u = urlparse(args.base)
    if u.scheme != "http" or u.hostname not in ("127.0.0.1", "localhost", "::1") or u.username or u.path not in ("", "/") or u.query or u.fragment:
        p.error("An isolated loopback origin is required.")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("WEAVE_BROWSER_EXECUTABLE"))
        with browser:
            if args.scenario in ("lifecycle", "all"):
                phase_flow(browser, args.base, False)
                print("PASS desktop lifecycle: Strict Mode, slow handoffs, overlapping requests, portal, inline refresh")
                phase_flow(browser, args.base, True)
                print("PASS small-screen lifecycle: dark branding, reduced motion, unmount/cancel, standalone emulation")
                terminal_paths(browser, args.base)
                deadline(browser, args.base)
                print("PASS session/data/redirect terminals, retry, recovery deadline and foreign-tenant branding")
            if args.scenario in ("sessions", "all"):
                session_paths(browser, args.base)
                print("PASS real protected route: expired session, failure, role and school redirects")
            if args.scenario in ("directory", "all"):
                directory_flow(browser, args.base)
                print("PASS real student directory: delayed initial data, pagination and filtering")
            if args.scenario in ("reports", "all"):
                reports_success(browser, args.base)
                print("PASS real report and assignment workspaces: successful prerequisites and delayed list data")
            if args.scenario in ("mobile-app", "all"):
                full_app_mobile(browser, args.base)
                print("PASS whole-app mobile standalone: no second app-rendered splash")
            if args.scenario in ("matrix", "all"):
                matrix(browser, args.base, args.role, args.timeout_ms)


if __name__ == "__main__":
    main()
