def reveal_reader_tools(page):
    """Activate the reader's accessible entry before using a collapsed toolbar."""
    page.locator("#paper .reader-flow").wait_for(state="attached")
    if page.locator("body[data-novel-tools-hidden]").count():
        page.get_by_role("button", name="显示阅读工具", exact=True).press("Enter")


def open_chapter_steps(page):
    reveal_reader_tools(page)
    toggle = page.locator("#toc-toggle")
    if toggle.is_visible() and toggle.get_attribute("aria-expanded") == "false":
        toggle.click()
