"""Browser plugin not available: real Chrome, normal reader -> settings -> return."""
import pytest
from playwright.sync_api import expect
from test_manga_reader_hand_layout_web import reader as reader, import_and_read, open_settings


@pytest.mark.parametrize("width,height", [(320,740), (1180,820), (740,360)])
@pytest.mark.parametrize("scale", [1, 2])
def test_settings_scroll_within_viewport_and_return_to_same_page(reader, tmp_path, width, height, scale):
    base, page, cdp = reader
    page.set_viewport_size(dict(width=width, height=height))
    import_and_read(base, page, "Harbor")
    page.evaluate("scale => document.documentElement.style.fontSize = (scale*100)+'%'", scale)
    expect(page).to_have_title("Harbor · 漫画阅读")
    open_settings(page, cdp)
    panel = page.get_by_role("region", name="漫画阅读设置")
    expect(panel).to_be_visible()
    bounds = panel.bounding_box()
    assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width + 1
    assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= height + 1
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert panel.evaluate("el => getComputedStyle(el).overflowY === 'auto'")
    page.screenshot(path=tmp_path / f"settings-initial-{width}-{scale}.png")
    # An advanced control is reached by scrolling the settings, without moving the book.
    page.get_by_label("本章预读").select_option("0")
    page.locator("#image-settings-open").click()
    expect(page.locator("#image-settings")).to_be_visible()
    expect(page.get_by_role("heading", name="操作与布局")).to_be_hidden()
    page.locator("#image-saturation").fill("90")
    expect(page.locator("#image-saturation")).to_have_value("90")
    page.get_by_role("button", name="返回阅读设置", exact=True).click()
    expect(page.get_by_role("heading", name="操作与布局")).to_be_visible()
    page.locator("#settings-close").scroll_into_view_if_needed()
    finish = page.locator("#settings-close").bounding_box()
    assert finish["y"] >= 0 and finish["y"] + finish["height"] <= height + 1
    page.screenshot(path=tmp_path / f"settings-{width}-{scale}.png")
    page.locator("#settings-close").click()
    expect(panel).to_be_hidden()
    expect(page.locator("#settings-btn")).to_be_focused()
    expect(page.locator("#reader-page-label")).to_contain_text("1 / 5")
    expect(page.locator("#manga-page-0")).to_be_in_viewport()
    page.screenshot(path=tmp_path / f"reader-{width}-{scale}.png")
