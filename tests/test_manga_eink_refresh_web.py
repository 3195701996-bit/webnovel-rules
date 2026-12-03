from test_manga_image_settings_web import close_settings, open_image_settings, sample
from test_manga_reader_magnifier import expect, survey_atlas as survey_atlas


def test_regular_web_explains_hardware_limit_inside_image_settings(atlas):
    page, _ = atlas("paged", width=390)
    image = page.locator("#stage img").first
    before = sample(image, page)
    open_image_settings(page)
    expect(page.get_by_text("网页无法请求墨水屏硬件全刷")).to_be_visible()
    expect(page.get_by_role("button", name="整屏刷新频率", exact=False)).to_have_count(0)
    close_settings(page)
    assert sample(image, page) == before
