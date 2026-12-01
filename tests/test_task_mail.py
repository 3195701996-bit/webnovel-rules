import concurrent.futures
from pathlib import Path

import pytest

from engine import task_mail as mail


def relay(**updates):
    return {**mail.DEFAULT, "enabled": True, "security": "loopback", "host": "127.0.0.1", "port": 2525,
            "sender": "local@reader.test", "recipient": "inbox@reader.test", **updates}


def test_credentials_stay_local_to_server_and_account(tmp_path, monkeypatch):
    from app import app
    from engine import config
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    client = app.test_client()
    path = "/api/task-mail"
    assert client.get(path).json["config"]["enabled"] is False and not list(tmp_path.iterdir())
    tls = relay(security="starttls", username="reader", password="fixture-secret")
    assert client.post(path + "/config", json=tls, environ_base={"REMOTE_ADDR": "192.0.2.99"}).status_code == 403
    assert client.post(path + "/config", json=tls).status_code == 200
    overview = client.get(path)
    assert overview.json["config"]["has_password"] and b"fixture-secret" not in overview.data
    assert "no-store" in overview.headers["Cache-Control"]
    tls["password"] = ""
    assert client.post(path + "/config", json=tls).status_code == 200
    for changed in ({"host": "mail.example"}, {"port": 2465}, {"security": "tls"}, {"username": "other"}):
        assert client.post(path + "/config", json={**tls, **changed}).status_code == 400
    for invalid in ({"host": "mail.example"}, {"recipient": "a@b.test\r\nCc: b@b.test"},
                    {"sender": "a@b.test, c@d.test"}, {"port": True}, {"security": "plain"}):
        assert client.post(path + "/config", json=relay(**invalid)).status_code == 400
    with mail.database(tmp_path) as db:
        assert mail.config(db)["password"] == "fixture-secret"
    monkeypatch.setattr(config, "IS_MOBILE", True)
    assert client.get(path).status_code == 404


def test_duplicate_enrollment_paused_batch_and_store_recovery(tmp_path):
    mail.configure(tmp_path, relay())
    job = {"id": "t1", "created_at": "original", "status": "running", "title": "长书"}
    def subscribe(_):
        mail.subscribe(tmp_path, job["id"], job, job["title"], "original")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(subscribe, range(8)))
    with pytest.raises(ValueError):
        mail.subscribe(tmp_path, "t1", job, "长书", "older")
    for state in ("running", "queued", "paused", "cancel"):
        mail.persisted(tmp_path, {**job, "status": state})
    mail.persisted(tmp_path, {**job, "status": "error", "mail_attempt": "other"})
    row, = mail.view(tmp_path)[1]
    assert row["state"] == "waiting"
    result = {**job, "status": "done", "progress": {"failed": 2, "completed": 8, "total": 10}}
    # The disk write succeeded just before process loss; replay it twice.
    for _ in range(2):
        mail.reconcile(tmp_path, lambda *_: result)
        mail.persisted(tmp_path, result)
    row, = mail.view(tmp_path)[1]
    assert row["state"] == "pending" and row["outcome"] == "下载完成，有缺失"
    with mail.database(tmp_path) as db:
        assert "失败章节：2" in db.execute("SELECT body FROM notices").fetchone()[0]
    mail.configure(tmp_path, relay(recipient="other@reader.test"))
    assert not mail.dispatch(tmp_path)
    assert mail.view(tmp_path)[1][0]["state"] == "cancelled"
    with pytest.raises(ValueError):
        mail.change(tmp_path, row["id"], "retry")
    mail.subscribe(tmp_path, "t1", job, "长书", "original")
    mail.reconcile(tmp_path, lambda *_: {**job, "mail_attempt": "replacement"})
    assert all(r["state"] == "cancelled" for r in mail.view(tmp_path)[1])


def test_global_disable_cancels_pending_and_unwatched_stay_quiet(tmp_path):
    job = {"id": "t1", "created_at": "a", "status": "running"}
    mail.persisted(tmp_path, {**job, "status": "done"})
    assert not list(Path(tmp_path).iterdir())
    mail.configure(tmp_path, relay())
    mail.subscribe(tmp_path, "t1", job, "长书", "a")
    mail.persisted(tmp_path, {**job, "status": "error"})
    mail.configure(tmp_path, {"enabled": False})
    mail.configure(tmp_path, relay())
    assert not mail.dispatch(tmp_path)
    row, = mail.view(tmp_path)[1]
    assert row["state"] == "cancelled" and row["attempts"] == 0
