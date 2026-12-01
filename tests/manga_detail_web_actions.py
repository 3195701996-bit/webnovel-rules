"""Open the actual manga detail tools through the visible controls."""
from urllib.parse import urlsplit


def open_manga_tools(page):
    from playwright.sync_api import expect

    if urlsplit(page.url).path == "/manga_detail" and not page.locator("#detail-more").is_visible():
        trigger = page.get_by_role("button", name="更多操作", exact=True)
        expect(trigger).to_be_enabled()
        trigger.press("Enter")
        expect(page.get_by_role("dialog", name="更多操作", exact=True)).to_be_visible()


def close_manga_tools(page):
    menu = page.get_by_role("dialog", name="更多操作", exact=True)
    if menu.is_visible():
        menu.get_by_role("button", name="关闭", exact=True).press("Enter")
