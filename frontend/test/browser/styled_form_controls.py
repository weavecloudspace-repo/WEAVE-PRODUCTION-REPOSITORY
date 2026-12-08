"""Loopback Chromium coverage for the shared Weave-styled form controls."""
import os

from playwright.sync_api import expect, sync_playwright

ROOT = "http://127.0.0.1:4189"
PATH = "/test/browser/fixtures/styled-form-controls.html"


def desktop(browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(ROOT + "/") else route.abort())
    page.goto(ROOT + PATH)
    trigger = page.get_by_role("combobox", name="School", exact=True)
    expect(page.get_by_role("combobox", name="Disabled choice")).to_be_disabled()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_text("Please select an option.")).to_be_visible()
    expect(trigger).to_be_focused()
    trigger.press("ArrowDown")
    expect(page.get_by_role("option", name="Choose school")).to_be_focused()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(page.get_by_role("option", name="Cedar")).to_be_focused()
    page.keyboard.press("Enter")
    expect(trigger).to_have_text("Cedar")
    expect(trigger).to_be_focused()
    page.get_by_role("button", name="Save").click()
    expect(page.locator("output")).to_have_text("c")
    trigger.press("Enter")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(page.get_by_role("listbox")).to_have_count(0)
    trigger.press("Enter")
    page.keyboard.press("Tab")
    expect(page.get_by_role("textbox", name="Feedback")).to_be_focused()
    expect(page.get_by_role("listbox")).to_have_count(0)
    assert page.locator("textarea").evaluate("node => getComputedStyle(node).borderTopStyle") == "solid"
    page.get_by_role("button", name="Open modal").click()
    page.get_by_role("button", name="Choose submission deadline").click()
    hour = page.get_by_role("combobox", name="Deadline hour")
    hour.click()
    expect(page.get_by_role("option", name="17", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(hour).to_be_focused()
    expect(page.get_by_role("dialog", name="Submission deadline calendar")).to_be_visible()
    hour.click()
    page.get_by_role("option", name="18", exact=True).click()
    expect(hour).to_have_text("18")
    expect(page.get_by_role("dialog", name="Submission deadline calendar")).to_be_visible()
    page.close()


def mobile(browser):
    page = browser.new_page(
        viewport={"width": 390, "height": 844},
        is_mobile=True, has_touch=True, color_scheme="dark",
    )
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(ROOT + "/") else route.abort())
    page.goto(ROOT + PATH)
    trigger = page.get_by_role("combobox", name="School", exact=True)
    trigger.tap()
    menu = page.get_by_role("listbox")
    expect(menu).to_be_visible()
    assert menu.bounding_box()["width"] < 390
    assert menu.evaluate("node => getComputedStyle(node.parentElement).backgroundColor") == "rgb(17, 24, 39)"
    page.get_by_role("option", name="Alpha", exact=True).tap()
    expect(trigger).to_have_text("Alpha")
    expect(menu).to_have_count(0)
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("WEAVE_BROWSER_EXECUTABLE"))
        desktop(browser)
        mobile(browser)
        print("Styled controls passed in desktop Chromium and touch/dark viewport emulation.")
