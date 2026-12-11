"""Real TLS Komga, never a substitute implementation of OPDS."""
from hashlib import sha256
import json
import os
from pathlib import Path
import socket

from PIL import Image
import pytest

from engine import opds_connections as private
from server import state, novel_api


@pytest.fixture
def real_private_opds(isolated_comic_library, tmp_path, monkeypatch):
    path=os.getenv('WR_PRIVATE_OPDS_FIXTURE_JSON')
    if not path:pytest.skip('requires an independently started TLS Komga producer')
    f=json.loads(Path(path).read_text())
    assert Path(f['ca']).is_file() and f['url'].startswith('https://127.0.0.1:')
    client,directory=isolated_comic_library
    monkeypatch.setattr(state,'DATA_DIR',str(tmp_path/'private-settings'))
    monkeypatch.setattr(novel_api,'BOOKS_DIR',str(tmp_path/'books'))
    monkeypatch.setenv('SSL_CERT_FILE',f['ca'])
    return dict(**f,client=client,library=directory)


def connect(f,mode='basic'):
    return f['client'].post('/api/opds/connections',json=dict(name='真实 HTTPS 书库',url=f['url'],auth=mode,
        username=f['username'],secret=f['secret'] if mode=='basic' else f['first']))


def scope(row,**args):
    return dict(connection=row['id'],revision=row['revision'],**args)


@pytest.mark.parametrize('mode',['basic','api_key'])
def test_actual_tls_catalog_originals_and_local_reads(real_private_opds,mode):
    f=real_private_opds;c=f['client']
    reply=connect(f,mode)
    assert reply.status_code==200,reply.json
    row=reply.json['item']
    root=c.post('/api/opds/browse',json=scope(row)).json
    latest=next(item['url'] for item in root['sections'][0]['navigation'] if item['title']=='Latest books')
    feed=c.post('/api/opds/browse',json=scope(row,url=latest)).json
    books=feed['sections'][0]['books']
    assert sorted(x['files'][0]['format'] for x in books)==['cbz','cbz','epub']
    outcomes=[]
    for book in books:
        file=book['files'][0]
        response=c.post('/api/opds/import',json=scope(row,**{**file,'title':book['title']}))
        assert response.status_code==201,response.json
        output=response.json
        if file['format']=='epub':
            raw=c.get('/api/books/'+output['key']+'/original').data
            assert sha256(raw).hexdigest()==f['files']['航道测量手记.epub']
            detail=c.get('/api/books/'+output['key']).json
            assert len(detail['chapters'])==2
            assert '水深数据逐项核对' in c.get('/api/books/'+output['key']+'/chapter/2').json['content']
        else:
            root=f['library']/'downloads/local_cbz'/output['key']
            raw=(root/'original.cbz').read_bytes()
            assert sha256(raw).hexdigest() in f['files'].values()
            path='/api/manga/local_cbz/'+output['key']
            chapter=c.get(path).json['chapters'][0]['id']
            pages=c.get(path+'/chapter/'+chapter+'/urls?catalog=local').json['images']
            assert len(pages)==3
            from io import BytesIO
            for page,color in zip(pages,[(0,128,128),(255,165,0),(0,0,128)]):
                with Image.open(BytesIO(c.get(page['url']).data)) as image:
                    assert image.size==(386,570) and image.getpixel((16,16))[:3]==color
        outcomes.append(output)
    assert c.delete('/api/opds/connections/'+row['id'],json=dict(revision=row['revision'])).status_code==200
    for output in outcomes:
        path=('/api/manga/local_cbz/' if output.get('source') else '/api/books/')+output['key']
        assert c.get(path).status_code==200


def test_tls_chain_and_hostname_are_verified(real_private_opds,monkeypatch):
    f=real_private_opds
    monkeypatch.delenv('SSL_CERT_FILE',raising=False)
    reply=connect(f)
    assert reply.status_code==502,reply.json
    assert not f['client'].get('/api/opds/connections').json['items']
    monkeypatch.setenv('SSL_CERT_FILE',f['ca'])
    assert connect(f).status_code==200
    original=socket.getaddrinfo
    def wrong_host(host,*args,**kwargs):
        return original('127.0.0.1' if host=='wrong.invalid' else host,*args,**kwargs)
    monkeypatch.setattr(socket,'getaddrinfo',wrong_host)
    bad=dict(name='错误证书主机',url=f['url'].replace('127.0.0.1','wrong.invalid'),auth='basic',
             username=f['username'],secret=f['secret'])
    reply=f['client'].post('/api/opds/connections',json=bad)
    assert reply.status_code==502,reply.json
    assert len(f['client'].get('/api/opds/connections').json['items'])==1
