def reveal_reader_tools(page):
    """Activate the reader's accessible entry before using a collapsed toolbar."""
    if page.locator("body[data-novel-tools-hidden]").count():
        page.get_by_role("button", name="显示阅读工具", exact=True).press("Enter")
