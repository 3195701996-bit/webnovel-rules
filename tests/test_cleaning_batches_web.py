"""Drive genuine checkpoint creation, historical differences and partial recovery in Chrome."""
from pathlib import Path

import pytest
import test_novel_cleaning_rules_web as rules_web
from novel_detail_web_actions import open_novel_tools

from engine import cleaning_batches, text_recovery
from server import novel_api

books = rules_web.books
expect = pytest.importorskip('playwright.sync_api').expect


def button(scope, name):
    return scope.get_by_role('button', name=name, exact=True)


def apply_batch(page, base, replacement):
    path = base + '/api/books/first/reclean'
    revision = page.request.get(path + '/rules').json()['revision']
    response = page.request.post(path + '/rules', data={'version': 1, 'revision': revision, 'rules': [
        {'kind': 'literal', 'find': '旧潮尺', 'replace': replacement}]})
    assert response.ok
    preview = rules_web.open_preview(page, base, 'first')
    with page.expect_response(lambda r: r.url == path and r.request.method == 'POST') as result:
        button(preview, '确认清洗（2 章）').press('Enter')
    batch = result.value.json()['batch_id']
    button(preview, '查看本次检查点').click()
    dialog = page.locator('#clean-batches')
    expect(button(dialog, '确认恢复（2 章）')).to_be_enabled()
    button(dialog, '关闭').click()
    button(preview, '关闭').click()
    return batch


def open_history(page, base):
    page.goto(base + '/novel_detail?key=first')
    open_novel_tools(page)
    button(page, '清洗批次').press('Enter')
    return page.locator('#clean-batches')


def select_batch(dialog, ident):
    dialog.get_by_role('button').filter(has_text=ident[:8]).click()
    expect(dialog.get_by_role('heading', level=2)).to_have_text('核对清洗批次')
    expect(dialog.locator('section')).to_have_count(2)


@pytest.mark.parametrize('width', [320, 1280])
def test_actual_history_conflict_retry_reopen_and_txt(reader_browser, books, tmp_path, monkeypatch, width):
    base, page = reader_browser
    page.set_viewport_size({'width': width, 'height': 730})
    page.set_default_timeout(6000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    files = rules_web.files(books, 'first')
    originals = [path.read_bytes() for path in files]
    older = apply_batch(page, base, '甲本潮尺')
    middle = [p.read_bytes() for p in files]
    newer = apply_batch(page, base, '乙本潮尺')
    latest = [p.read_bytes() for p in files]
    dialog = open_history(page, base)
    expect(dialog.locator('.batch-item').first).to_contain_text(newer[:8])
    select_batch(dialog, older)
    expect(button(dialog, '确认恢复（0 章）')).to_be_disabled()
    compare = button(dialog, '核对版本与差异').first
    compare.press('Enter')
    expect(dialog.locator('pre').first).to_contain_text('旧潮尺')
    expect(dialog.locator('pre').last).to_contain_text('甲本潮尺')
    dialog.get_by_text('核对三个版本的 SHA-256').press('Enter')
    expect(dialog.locator('dd').first).to_be_visible()
    expect(dialog.locator('dd')).to_have_count(3)
    assert all(len(value) == 64 for value in dialog.locator('dd').all_text_contents())
    assert dialog.evaluate('el => el.scrollWidth <= el.clientWidth')
    page.screenshot(path=tmp_path / f'batch-diff-{width}.png')
    page.keyboard.press('Escape')
    expect(compare).to_be_focused()
    button(dialog, '返回批次列表').press('Enter')
    select_batch(dialog, newer)
    # This edit lands after the batch was previewed and before the actual POST.
    files[1].write_text('读者校对的新原句。', encoding='utf-8')
    confirm = button(dialog, '确认恢复（2 章）')
    if width == 320:
        device = page.context.new_cdp_session(page)
        device.send('Emulation.setTouchEmulationEnabled', {'enabled': True})
        box = confirm.bounding_box()
        point = {'x': box['x'] + box['width'] / 2, 'y': box['y'] + box['height'] / 2}
        device.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [point]})
        device.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    else:
        confirm.press('Enter')
    expect(dialog.get_by_role('status')).to_contain_text('本次恢复 1 章。1 章版本冲突')
    assert files[0].read_bytes() == middle[0] and files[1].read_text() == '读者校对的新原句。'
    expect(dialog.locator('section').last).to_contain_text('版本冲突')
    page.screenshot(path=tmp_path / f'batch-conflict-{width}.png')
    files[1].write_bytes(latest[1])
    button(dialog, '重新核对').click()
    write = cleaning_batches.atomic_write_text

    def no_space(path, *args, **kwargs):
        if Path(path) == files[1]:
            raise OSError('合成存储写入失败')
        return write(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(cleaning_batches, 'atomic_write_text', no_space)
        button(dialog, '确认恢复（1 章）').click()
        expect(dialog.get_by_role('status')).to_contain_text('1 章处理失败')
        expect(dialog.locator('section').last).to_contain_text('合成存储写入失败')
    with monkeypatch.context() as patch:
        patch.setattr(novel_api, '_rebuild_book_txt_local', lambda *args: (False, '合成 TXT 合并失败'))
        button(dialog, '确认恢复（1 章）').press('Enter')
        expect(dialog.get_by_role('status')).to_contain_text('合成 TXT 合并失败')
    assert [p.read_bytes() for p in files] == middle
    files[1].write_bytes(latest[1])
    dialog = open_history(page, base)
    select_batch(dialog, newer)
    button(dialog, '仅重建全文 TXT').press('Enter')
    expect(dialog.get_by_role('status')).to_have_text('本次恢复 0 章。全文 TXT 已重建。')
    assert files[1].read_bytes() == latest[1]
    assert '乙本潮尺' in (files[0].parent / 'book.txt').read_text()
    button(dialog, '返回批次列表').click()
    select_batch(dialog, older)
    button(dialog, '确认恢复（1 章）').click()
    expect(dialog.get_by_role('status')).to_contain_text('本次恢复 1 章')
    assert files[0].read_bytes() == originals[0] and files[1].read_bytes() == latest[1]
    assert not errors


def test_legacy_history_and_lost_post_response(reader_browser, books):
    base, page = reader_browser
    first, _ = rules_web.files(books, 'first')
    old = first.read_text()
    text_recovery.save_cleaned_cache(first.parent, first.name, old, old + '早期校订。')
    dialog = open_history(page, base)
    expect(dialog.get_by_text('尚无批次检查点。', exact=False)).to_be_visible()
    button(dialog, '关闭').click()
    expect(button(page, '清洗批次')).to_be_focused()
    batch = apply_batch(page, base, '一版潮尺')
    dialog = open_history(page, base)
    select_batch(dialog, batch)
    route_pattern = '**/batches/*/restore'

    def lose_response(route):
        assert route.fetch().json()['restored'] == 2
        route.fulfill(status=503, json={'error': '合成连接中断'})

    page.route(route_pattern, lose_response)
    button(dialog, '确认恢复（2 章）').press('Enter')
    expect(dialog.get_by_role('status')).to_contain_text('未收到完整结果')
    page.unroute(route_pattern, lose_response)
    button(dialog, '重新核对').click()
    expect(button(dialog, '确认恢复（0 章）')).to_be_disabled()
    expect(dialog.get_by_text('已在清洗前版本', exact=True)).to_have_count(2)
    assert first.read_text() == old + '早期校订。'
    button(dialog, '关闭').click()
    open_novel_tools(page)
    button(page, '恢复清洗前原文').click()
    recovery = page.get_by_role('dialog', name='恢复清洗前原文')
    expect(recovery.get_by_role('checkbox').first).to_be_visible()
