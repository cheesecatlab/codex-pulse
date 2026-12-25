import hashlib
import io
import json
import subprocess
import tarfile
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import main
from collectors import codex_usage
from core import database, login


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    monkeypatch.setattr(database, "DB", tmp_path / "data.db")
    monkeypatch.setattr(main, "status", dict(usage_errors=[], owner="local", plan=None))
    monkeypatch.setattr(main, "cfg", main.cfg.model_copy(update={
        "offline": False, "ccusage": False, "monthly_budget_usd": None, "rss_sources": {}}))
    monkeypatch.setattr(login, "message", "")
    monkeypatch.setattr(login, "executable", lambda: tmp_path / "codex")
    database.init()
    # Don't start scheduled jobs during the simulated browser flow.
    return TestClient(main.app, base_url="http://127.0.0.1:8765", headers={"X-Pulse":"1"})


def finish():
    assert login.lock.acquire(timeout=3)
    login.lock.release()


def test_first_login(client, tmp_path, monkeypatch):
    calls = []
    proceed = Event()
    def run(args, **kw):
        calls.append(args)
        assert proceed.wait(timeout=3)
        tokens = {"access_token":"never-expose-this", "account_id":"sample"}
        (tmp_path / "auth.json").write_text(json.dumps({"tokens":tokens}))
        return SimpleNamespace(returncode=0)
    def usage(now, tokens):
        assert tokens["account_id"] == "sample"
        return [("short","5 小时额度",55,now+7200,0), ("long","7 天额度",75,now+400000,0)], "plus"
    monkeypatch.setattr(login.subprocess, "run", run)
    monkeypatch.setattr(codex_usage, "subscription", usage)
    assert client.get("/api/status").json()["login"]["busy"] is False
    try:
        for _ in range(2):
            assert client.post("/api/login", json={}).json()["login"]["busy"]
    finally:
        proceed.set()
        finish()
    assert calls == [[str(tmp_path / "codex"), "login"]]
    r = client.get("/api/status")
    assert "never-expose-this" not in r.text and "login" not in r.json()
    assert r.json()["plan"] == "plus" and len(r.json()["windows"]) == 2
    (tmp_path / "auth.json").unlink()
    assert client.get("/api/status").json()["windows"] == []


def test_consent_and_offline(client, monkeypatch):
    monkeypatch.setattr(login, "executable", lambda: None)
    assert client.post("/api/login", json={}).status_code == 409
    assert client.post("/api/login", json={}, headers={"Origin":"https://example.com"}).status_code == 403
    main.cfg.offline = True
    assert "login" not in client.get("/api/status").json()
    assert client.post("/api/login", json={"download":True}).status_code == 409


def test_timeout(client, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("codex", 300)
    monkeypatch.setattr(login.subprocess, "run", timeout)
    client.post("/api/login", json={})
    finish()
    assert "超时" in client.get("/api/status").json()["login"]["message"]


def test_component_verification(tmp_path, monkeypatch):
    import httpx
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        member = tarfile.TarInfo("codex-demo")
        member.size = 4
        t.addfile(member, io.BytesIO(b"demo"))
    data = buf.getvalue()
    binary = tmp_path / "codex"
    monkeypatch.setattr(login, "folder", tmp_path)
    monkeypatch.setattr(login, "binary", binary)
    monkeypatch.setattr(login, "asset", ("demo", "wrong"))
    from contextlib import contextmanager
    @contextmanager
    def fake(*args, **kwargs):
        yield httpx.Response(200, content=data, request=httpx.Request("GET","https://example.com"))
    monkeypatch.setattr(login.httpx, "stream", fake)
    with pytest.raises(ValueError):
        login.install()
    assert not binary.exists()
    monkeypatch.setattr(login, "asset", ("demo", hashlib.sha256(data).hexdigest()))
    assert login.install().read_bytes() == b"demo"
