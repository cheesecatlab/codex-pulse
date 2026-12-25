from datetime import datetime
import time

from fastapi.testclient import TestClient

import main
from core import database
from collectors.codex_usage import normalize, monthly
from collectors import codex_usage


def test_invalid_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    cfg = main.cfg.model_copy(update={"offline": False, "ccusage": False, "monthly_budget_usd": None})
    for content in ("{", "{}", '{"tokens":null}'):
        (tmp_path / "auth.json").write_text(content, encoding="utf-8")
        windows, details, warnings, _ = codex_usage.collect(cfg, int(time.time()), codex_usage.credentials())
        assert windows == [] and details is None and warnings


def test_monthly_budget(monkeypatch):
    from types import SimpleNamespace
    cfg = main.cfg.model_copy(update={"offline": False, "monthly_budget_usd": 40})
    monkeypatch.setattr(codex_usage, "subscription", lambda now, tokens: ([], None))
    monkeypatch.setattr(codex_usage.shutil, "which", lambda name: "npx")
    result = SimpleNamespace(stdout=b'{"daily":[{"date":"2025-12-02","totalTokens":20,"costUSD":10}]}')
    monkeypatch.setattr(codex_usage.subprocess, "run", lambda *a, **kw: result)
    windows, details, warnings, _ = codex_usage.collect(cfg, int(datetime(2025,12,3).timestamp()), {})
    assert not warnings and details["tokens"] == 20
    assert windows[0][2:4] == (75, int(datetime(2026,1,1).timestamp()))


def test_usage():
    w = {"used_percent": 21, "reset_at": 5000, "limit_window_seconds": 18000}
    result = normalize({"rate_limit":{"primary_window":w,"secondary_window":None}}, 100)
    assert result == [("primary_window", "5 小时额度",79,5000,None)]
    now = time.time()
    row = {"date":datetime.now().date().isoformat(),"costUSD":2,"totalTokens":80}
    assert monthly({"daily":[row]},now)["cost_usd"] == 2


def test_account_switch(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path/"session.db")
    monkeypatch.setattr(main, "status", {})
    monkeypatch.setattr(main, "cfg", main.cfg.model_copy(update={
        "offline":False, "ccusage":False, "monthly_budget_usd":None}))
    tokens = {"account_id":"first", "access_token":"private"}
    monkeypatch.setattr(codex_usage, "credentials", lambda: tokens)
    class Response:
        def raise_for_status(self):
            return self
        def json(self):
            return {"plan_type":"future_plan", "rate_limit_reset_credits":{"available_count":2},
                    "rate_limit":{"window":{"used_percent":8,"reset_at":int(time.time())+600}}}
    monkeypatch.setattr(codex_usage.httpx, "get", lambda *args, **kwargs: Response())
    database.init(main.account())
    main.refresh_usage()
    before = main.add(main.Card(source="personal"))
    assert before["plan"] == "future_plan" and before["official_cards"] == 2
    assert "private" not in str(before) and main.account() not in str(before)
    tokens["account_id"] = "second"
    after = main.state()
    assert not after["windows"] and not after["cards"] and not after["plan"]
    tokens["account_id"] = "first"
    assert main.state()["cards"][0]["source"] == "personal"


def test_wechat_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(database, "DB", tmp_path / "test.db")
    monkeypatch.setattr(main.cfg, "offline", True)
    monkeypatch.setattr(main.cfg, "apprise_urls", ["windows://"])
    with TestClient(main.app, base_url="http://127.0.0.1:8765", headers={"X-Pulse":"1"}) as c:
        key = "SCT12345T" + "a"*32
        assert c.post("/api/wechat", json={"sendkey":"invalid"}).status_code == 422
        saved = c.post("/api/wechat", json={"sendkey":key})
        assert saved.json()["wechat"] and key not in saved.text
        assert not c.post("/api/wechat", json={"sendkey":""}).json()["wechat"]
        assert main.cfg.apprise_urls == ["windows://"]


def test_local_api(tmp_path,monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path/"test.db")
    monkeypatch.setattr(main.cfg,"offline",True)
    with TestClient(main.app,base_url="http://127.0.0.1:8765",headers={"X-Pulse":"1"}) as c:
        assert "Codex Pulse" in c.get("/web/index.html").text
        assert c.get("/api/status").json()["windows"] == []
        assert c.post("/api/refresh").status_code == 200
        future = int(time.time()) + 6000
        assert c.post("/api/calibrate",json={"remaining_pct":101,"reset_at":future}).status_code == 422
        assert c.post("/api/calibrate",json={"remaining_pct":0,"reset_at":future}).status_code == 200
        cards = c.post("/api/cards",json={"source":"测试","expires_at":future,"quantity":2}).json()
        assert cards["available_cards"] == 2
        assert c.get("/api/advice").json()["title"] == "最佳用卡时机"
        assert c.post("/api/cards/1/use").json()["available_cards"] == 1
        assert c.post("/api/cards/1/use").status_code == 409
        assert c.post("/api/cards/2/remove").json()["available_cards"] == 0
        assert c.post("/api/resume").json()["windows"] == []
        assert c.post("/api/refresh",headers={"origin":"https://example.com"}).status_code == 403
