"""Reach secondary novel actions through their keyboard-accessible disclosure."""


def open_novel_tools(page):
    from playwright.sync_api import expect

    tools = page.locator("#novel-tools")
    expect(tools).to_be_visible()
    if tools.get_attribute("open") is None:
        tools.locator("summary").press("Enter")
    expect(tools).to_have_attribute("open", "")
