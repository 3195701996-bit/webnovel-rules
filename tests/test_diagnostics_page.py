import pytest
from lxml import html


@pytest.fixture()
def page_client(monkeypatch):
    import app
    monkeypatch.setattr(app, "_auth_enabled", False)
    return app.app.test_client()


def test_diagnostics_page_and_main_navigation(page_client):
    response = page_client.get('/diagnostics')
    assert response.status_code == 200
    text = response.get_data(as_text=True)
    assert '运行诊断 · webnovel_rules' in text
    assert 'id="report-download" type="button" disabled' in text
    assert 'readonly' in text and '/static/js/diagnostics.js' in text
    for path in ['/', '/library', '/tasks_page', '/manga']:
        root = page_client.get(path)
        assert root.status_code == 200
        root_nav = html.fromstring(root.get_data(as_text=True))
        settings, = root_nav.xpath('//nav[@aria-label="主导航"]/a[normalize-space()="设置"]/@href')
        response = page_client.get(settings)
        assert response.status_code == 200
        settings_page = html.fromstring(response.get_data(as_text=True))
        diagnostics, = settings_page.xpath('//main//a[normalize-space()="运行诊断与报告"]/@href')
        assert diagnostics == '/diagnostics'
    # 来源管理仍保留直达诊断的入口。
    sources = page_client.get('/sources')
    assert sources.status_code == 200
    assert 'href="/diagnostics"' in sources.get_data(as_text=True)


def test_diagnostics_page_inherits_login_protection(page_client, monkeypatch):
    import app
    monkeypatch.setattr(app, "_auth_enabled", True)
    response = page_client.get('/diagnostics')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login')
    for path in ['/api/diagnostics/report', '/api/diagnostics/events']:
        response = page_client.get(path)
        assert response.status_code == 401
        assert response.get_json()['code'] == 'UNAUTHORIZED'
