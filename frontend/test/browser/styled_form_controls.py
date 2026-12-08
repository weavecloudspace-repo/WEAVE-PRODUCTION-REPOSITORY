"""Loopback Chromium coverage for the shared Weave-styled form controls."""
import os

from playwright.sync_api import expect, sync_playwright

ROOT = "http://127.0.0.1:4189"
PATH = "/test/browser/fixtures/styled-form-controls.html"


def assert_inset(field, focus=True):
    if focus:
        field.focus()
    style = field.evaluate("""node => {
      const inner = getComputedStyle(node);
      const shell = getComputedStyle(node.parentElement);
      return [inner.borderTopWidth, inner.backgroundColor, inner.boxShadow,
        parseFloat(shell.borderTopWidth), shell.boxShadow];
    }""")
    assert style[:3] == ["0px", "rgba(0, 0, 0, 0)", "none"], style
    assert style[3] > 0 and style[4] != "none", style


def desktop(browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(ROOT + "/") else route.abort())
    page.goto(ROOT + PATH)
    trigger = page.get_by_role("combobox", name="School", exact=True)
    expect(page.get_by_role("combobox", name="Disabled choice")).to_be_disabled()
    page.get_by_role("button", name="Save", exact=True).click()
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
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.locator("output")).to_have_text("c")
    trigger.press("Enter")
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(page.get_by_role("listbox")).to_have_count(0)
    trigger.press("Enter")
    page.keyboard.press("Tab")
    expect(page.get_by_role("textbox", name="Feedback")).to_be_focused()
    expect(page.get_by_role("listbox")).to_have_count(0)
    assert page.locator("textarea#feedback").evaluate("node => getComputedStyle(node).borderTopStyle") == "solid"
    date = page.get_by_role("button", name="Date range")
    expect(page.get_by_role("button", name="Disabled calendar")).to_be_disabled()
    expect(page.locator('input[type="date"]:visible')).to_have_count(0)
    date.press("Enter")
    calendar = page.get_by_role("dialog", name="Date range picker")
    expect(calendar.get_by_role("button", name="Wednesday, February 28, 2024")).to_be_focused()
    expect(calendar.get_by_role("button", name="Tuesday, February 27, 2024")).to_be_disabled()
    page.keyboard.press("ArrowRight")
    expect(calendar.get_by_role("button", name="Thursday, February 29, 2024")).to_be_focused()
    page.keyboard.press("Enter")
    expect(date).to_contain_text("Feb 29, 2024")
    expect(date).to_be_focused()
    date.click()
    calendar.get_by_role("button", name="Clear").click()
    expect(date).to_contain_text("Choose date")
    page.get_by_role("button", name="Save date").click()
    expect(page.get_by_role("alert")).to_be_visible()
    effective = page.get_by_role("button", name="Effective")
    expect(effective).to_be_focused()
    effective.click()
    page.get_by_role("dialog", name="Effective picker").get_by_role("button", name="Today").click()
    expected_date = page.locator('input[name="effective"]').input_value()
    page.get_by_role("button", name="Save date").click()
    expect(page.locator("output")).to_have_text(expected_date)

    page.get_by_role("button", name="Opening time").click()
    picker = page.get_by_role("dialog", name="Opening time picker")
    picker.get_by_role("textbox", name="Hour (24-hour)").fill("10")
    picker.get_by_role("textbox", name="Minute").fill("5")
    picker.get_by_role("button", name="Apply").click()
    expect(page.get_by_role("button", name="Opening time")).to_contain_text("10:05")

    page.get_by_role("button", name="Open modal").click()
    deadline = page.get_by_role("button", name="Choose submission deadline")
    deadline.click()
    picker = page.get_by_role("dialog", name="Submission deadline picker")
    expect(picker).to_be_visible()
    year = picker.get_by_role("textbox", name="Calendar year")
    year.fill("2028")
    year.press("Enter")
    expect(picker.get_by_role("button", name="Friday, December 8, 2028")).to_be_visible()
    page.keyboard.press("Escape")
    expect(deadline).to_be_focused()
    expect(page.get_by_role("dialog", name="Configure calendar")).to_be_visible()
    deadline.click()
    hour = picker.get_by_role("textbox", name="Hour (24-hour)")
    expect(hour).to_have_value("17")
    hour.fill("24")
    picker.get_by_role("button", name="Apply").click()
    expect(picker.get_by_role("alert")).to_have_text("Enter a valid time in 24-hour format.")
    hour.fill("18")
    picker.get_by_role("textbox", name="Minute").fill("7")
    picker.get_by_role("button", name="Apply").click()
    expect(deadline).to_contain_text("18:07")
    page.get_by_role("dialog", name="Configure calendar").get_by_role("button", name="Close modal").click()
    search = page.get_by_role("searchbox", name="Search workspace")
    page.keyboard.press("/")
    expect(search).to_be_focused()
    assert_inset(search, focus=False)
    search.fill("A")
    expect(search).to_have_value("A")
    map_field = page.get_by_role("textbox", name="Search school address or landmark")
    assert_inset(map_field)
    phone = page.get_by_role("textbox", name="Contact phone")
    assert_inset(phone)
    phone.fill("8012345678")
    expect(phone).to_have_value("8012345678")
    assert_inset(page.get_by_role("textbox", name="Chat message"))
    assert page.locator("textarea#feedback").evaluate("node => getComputedStyle(node).borderTopWidth") == "1px"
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
    date = page.get_by_role("button", name="Date range")
    date.tap()
    calendar = page.get_by_role("dialog", name="Date range picker")
    expect(calendar).to_be_visible()
    box = calendar.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 390
    assert box["y"] >= 0 and box["y"] + box["height"] <= 844
    assert calendar.evaluate("node => getComputedStyle(node).backgroundColor") == "rgb(17, 24, 39)"
    calendar.get_by_role("button", name="Thursday, February 29, 2024").tap()
    expect(date).to_contain_text("Feb 29, 2024")
    assert_inset(page.get_by_role("textbox", name="Search school address or landmark"))
    assert_inset(page.get_by_role("textbox", name="Contact phone"))
    assert_inset(page.get_by_role("textbox", name="Chat message"))
    page.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ.get("WEAVE_BROWSER_EXECUTABLE"))
        desktop(browser)
        mobile(browser)
        print("Styled controls passed in desktop Chromium and touch/dark viewport emulation.")
