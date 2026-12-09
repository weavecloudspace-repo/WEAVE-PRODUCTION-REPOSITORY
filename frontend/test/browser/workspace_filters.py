"""Verify filter restoration against real React routes with synthetic data."""
import os
import re
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import expect, sync_playwright

from dashboard_startup import TEST_ID, fixture_context, settled

BASE = "http://127.0.0.1:4177"
SECOND = "00000000-0000-4000-8000-000000000003"


def items(*rows):
    return dict(items=list(rows), total=len(rows))


def teacher_results(browser, phone=False):
    ctx, _ = fixture_context(browser, BASE, role="teacher", phone=phone)
    keep_second = True
    result_requests = []

    def academic(route):
        target = urlparse(route.request.url)
        if target.netloc != urlparse(BASE).netloc:
            route.abort()
            return
        path = target.path.removeprefix("/api/v1/teachers/academics/")
        if path == "assignments":
            assignments = [dict(id=TEST_ID, subject_name="Fixture English", class_name="JSS 1")]
            if keep_second:
                assignments.append(dict(id=SECOND, subject_name="Fixture Maths", class_name="JSS 2"))
            body = items(*assignments)
        elif path == "assessment-scheme":
            body = {"components": [dict(id=SECOND, name="Manual mark", position=1, maximum_score=100, is_examinable=False)]}
        elif path == "sessions":
            body = items(dict(id=TEST_ID, name="Fixture Session", is_current=True))
        elif path == "terms":
            body = items(dict(id=TEST_ID, academic_session_id=TEST_ID, name="Fixture Term", is_current=True))
        elif path.endswith("/students"):
            body = items(dict(id=TEST_ID, first_name="Test", last_name="Student", admission_number="FIXTURE001"))
        elif path == "results":
            result_requests.append(parse_qs(target.query).get("teacher_assignment_id", [""])[0])
            body = items()
        else:
            route.fallback()
            return
        route.fulfill(json=body)

    with ctx:
        ctx.route("**/api/v1/teachers/academics/**", academic)
        page = ctx.new_page()
        page.goto("/teacher/results", wait_until="domcontentloaded")
        settled(page)
        search = page.get_by_placeholder("Search students or admission number")
        expect(search).to_be_visible()
        page.get_by_text("Fixture English · JSS 1", exact=True).click()
        page.get_by_role("option", name=re.compile("Fixture Maths")).click()
        expect(page.get_by_text("Fixture Maths · JSS 2", exact=True)).to_be_visible()
        expect(search).to_be_visible()
        search.fill("FIXTURE001")
        result_requests.clear()
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text("Fixture Maths · JSS 2", exact=True)).to_be_visible()
        expect(search).to_have_value("FIXTURE001")
        assert "FIXTURE001" not in page.url
        assert result_requests and set(result_requests) == {SECOND}, result_requests

        keep_second = False
        result_requests.clear()
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_text("Fixture English · JSS 1", exact=True)).to_be_visible()
        expect(search).to_have_value("")
        assert result_requests and set(result_requests) == {TEST_ID}, result_requests


def admin_reports(browser):
    ctx, _ = fixture_context(browser, BASE, reports=True)
    with ctx:
        page = ctx.new_page()
        page.goto("/admin/academic/report-cards", wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="Report cards (1)", exact=True)).to_be_visible(timeout=15000)
        search = page.get_by_label(re.compile("^Search report cards", re.I))
        expect(search).to_be_visible()
        search.fill("Report Fixture")
        page.reload(wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="Report cards (1)", exact=True)).to_be_visible(timeout=15000)
        expect(search).to_have_value("Report Fixture")
        assert "Report" not in urlparse(page.url).query


if __name__ == "__main__":
    with sync_playwright() as playwright:
        with playwright.chromium.launch(executable_path=os.getenv("WEAVE_BROWSER_EXECUTABLE")) as browser:
            teacher_results(browser)
            teacher_results(browser, phone=True)
            print("PASS Teacher Results hard refresh and revoked-assignment fallback, desktop and touch emulation")
            admin_reports(browser)
            print("PASS Admin Report Cards search restored without exposing it in the URL")
