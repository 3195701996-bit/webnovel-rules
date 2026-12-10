import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import conftest
import sqlite3
import pytest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from test_rss_audio import publisher, paths, save

@pytest.mark.parametrize('run',range(30))
def test_race(publisher,tmp_path,monkeypatch,run):
    from app import app
    for name,entries in app.error_handler_spec.items():
        if name and 'enclosures' in name:
            handlers=entries[None]
            for kind in (sqlite3.Error,OSError):
                original=handlers[kind]
                def report(exc,_original=original):
                    print('AUDIO_STORAGE_CAUSE',repr(exc),getattr(exc,'sqlite_errorname',None),flush=True)
                    import traceback; traceback.print_exception(exc)
                    return _original(exc)
                monkeypatch.setitem(handlers,kind,report)
    client=app.test_client();_,path=paths(client)
    revision=client.get(path).json['current']['revision']
    start=Barrier(4)
    def call(_):
        start.wait(5)
        r=save(app.test_client(),path,len(publisher.mp3),revision)
        return r.status_code,r.json
    with ThreadPoolExecutor(4) as pool: responses=list(pool.map(call,range(4)))
    assert all(s==200 for s,_ in responses),responses
    assert sorted(r['created'] for _,r in responses)==[False,False,False,True]
