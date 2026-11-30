package com.webnovel.mobile

import com.chaquo.python.Python
import java.util.UUID

/** Only the external catalogs are synthetic. Flask routing, metadata parsing, grouping,
 * advisory storage, HTTP authentication and Compose navigation all run inside the installed app. */
internal class AdvisoryCatalog : AutoCloseable {
    val run = UUID.randomUUID().toString().take(8)
    val novel = "潮位交接簿 $run"
    val comic = "港务测绘图志 $run"
    val appendix = "港务测绘图志 · 夜班附录 $run"
    val primary = "harbor-survey-$run"
    val alternate = "harbor-register-$run"
    val url = "https://harbor-archive.invalid/editions/$run"
    val comicId = UUID.randomUUID().toString()
    val appendixId = UUID.randomUUID().toString()

    private val fixture = Python.getInstance().let { py ->
        val module = py.getModule("types").callAttr("ModuleType", "advisory_catalog")
        py.getModule("builtins").callAttr("exec", SOURCE, module.get("__dict__"))
        module.callAttr("mount", novel, comic, appendix, primary, alternate, url, comicId, appendixId)
    }

    fun resetEvaluation() { fixture.callAttr("reset") }
    fun receivedOff() = fixture.callAttr("received_off").toBoolean()
    fun freezeSources() { fixture.callAttr("freeze") }
    fun verify() { fixture.callAttr("verify") }
    override fun close() { fixture.callAttr("close") }

    private companion object {
        val SOURCE = """
            from contextlib import ExitStack
            from types import SimpleNamespace
            from unittest.mock import patch
            from urllib.parse import urlsplit
            import socket
            from flask import has_request_context, request, request_finished
            from engine import source_mgr
            from engine.fetcher import Fetcher
            from engine.manga import manager, mangadex
            from server import novel_api

            def mount(novel, comic, appendix, primary, alternate, url, cid, aid):
                stack = ExitStack()
                frozen = False
                violations = []
                off_responses = []
                def finished(sender, response, **kwargs):
                    if request.path == '/api/content-advisories/evaluate' and response.status_code == 200:
                        result = response.get_json()
                        if result['enabled'] is False and result['results'] and all(
                                row['status'] == 'off' for row in result['results']):
                            off_responses.append(True)
                def freeze():
                    nonlocal frozen
                    frozen = True

                def checking_advisories():
                    return has_request_context() and request.path.startswith('/api/content-advisories/')

                def source_request(target):
                    if frozen or checking_advisories():
                        violations.append(target)
                        raise AssertionError('Unexpected source lookup: ' + str(target))

                def verify():
                    assert not violations, violations

                def guarded(original):
                    def wrapper(*args, **kwargs):
                        if checking_advisories():
                            violations.append(original.__name__)
                            raise AssertionError('Advisory handler attempted a network operation')
                        return original(*args, **kwargs)
                    return wrapper

                # Both source rules use the same book URL and author; only the survey
                # edition has a genre. The other edition mentions the topic in prose.
                rules = dict(bookList='article', name='a@text', bookUrl='a@href',
                             author='b@text', kind='.genre@text', intro='p@text')
                records = [dict(uid=uid, bookSourceName=name,
                                bookSourceUrl='https://harbor-archive.invalid',
                                enabled=True, searchUrl='/search?q={{key}}', ruleSearch=rules,
                                exploreUrl='港务文档::/catalog', ruleExplore=rules, ruleBookInfo=rules)
                           for uid, name in [(primary, '水文测绘处'), (alternate, '港史档案处')]]

                def html(_, target, source=None, **kwargs):
                    source_request(target)
                    assert source['uid'] in (primary, alternate), source
                    # The fetched detail revises the earlier catalog classification.
                    tagged = (source['uid'] == primary) != (target == url)
                    tag = '<em class="genre">水文测量</em>' if tagged else ''
                    return (f'<article><a href="{url}">{novel}</a><b>沈工</b>{tag}'
                            '<p>四十二岁的轮班工程师和主管在水文测量值班室复核水尺记录。</p></article>')

                def manga_record(identifier, title, topics):
                    return dict(id=identifier, relationships=[
                        dict(type='author', attributes=dict(name='港务测绘处'))],
                        attributes=dict(title=dict(zh=title),
                            description=dict(en='Two office workers in their forties reconcile the port survey records.'),
                            tags=[dict(attributes=dict(name=dict(en=topic))) for topic in topics]))

                manga = [manga_record(cid, comic, ['Office Workers']), manga_record(aid, appendix, [])]
                def dex(target):
                    source_request(target)
                    path = urlsplit(target).path
                    if path == '/manga':
                        return dict(data=manga, total=len(manga))
                    for item in manga:
                        detail = '/manga/' + item['id']
                        if path == detail:
                            return dict(data=item)
                        if path == detail + '/feed':
                            return dict(offset=0, total=1, data=[
                                dict(id='shift-report', attributes=dict(chapter='1', title='交接复核'))])
                    raise AssertionError(target)

                try:
                    request_finished.connect(finished, weak=False)
                    stack.callback(request_finished.disconnect, finished)
                    for owner, name in [(socket, 'getaddrinfo'), (socket.socket, 'connect'),
                                        (socket.socket, 'connect_ex'), (socket.socket, 'sendto')]:
                        stack.enter_context(patch.object(owner, name, guarded(getattr(owner, name))))
                    stack.enter_context(patch.object(novel_api, 'load_enabled', return_value=records))
                    stack.enter_context(patch.object(novel_api, 'get_by_uid',
                        side_effect=lambda key: next((r for r in records if r['uid'] == key), None)))
                    stack.enter_context(patch.object(source_mgr, 'load_all', return_value=records))
                    stack.enter_context(patch.object(source_mgr, 'get_by_uid',
                        side_effect=lambda key: next((r for r in records if r['uid'] == key), None)))
                    stack.enter_context(patch.object(Fetcher, 'get', html))
                    stack.enter_context(patch.object(manager, 'list_adapters',
                        return_value=[dict(key='mangadex', name='MangaDex', version=mangadex.MangaDex.version)]))
                    stack.enter_context(patch.object(mangadex, '_get', dex))
                except BaseException:
                    stack.close()
                    raise
                return SimpleNamespace(close=stack.close, freeze=freeze, verify=verify,
                                       reset=off_responses.clear, received_off=lambda: bool(off_responses))
        """.trimIndent()
    }
}
