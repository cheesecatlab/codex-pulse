import time

import pytest

import main
from collectors.codex_usage import normalize
from core import advisor, database
from mac_app import summary


def test_partial_and_monthly():
    data = {"plan_type": "go", "rate_limit": {
        "primary_window": {"used_percent": 33, "limit_window_seconds": 30 * 86400, "reset_at": 999},
        "secondary_window": {"used_percent": None},
    }}
    assert normalize(data, 1) == [("primary_window", "月度额度", 67, 999, None)]


@pytest.mark.parametrize("plan,word", [
    ("go", "月"), ("free", "免费"), ("business_standard", "5 小时"),
    ("pro", "周"), ("pro_200", "周"), ("business-premium", "周"),
    ("team", "工作区"), ("enterprise", "管理员"), ("edu", "管理员"),
    ("future", "不预设"),
])
def test_plan_info(plan, word):
    assert word in advisor.plan_info(plan, [dict(label="7 天额度", scope="primary_window")])[0]


@pytest.fixture
def account(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path / "db")
    monkeypatch.setattr(main, "account", lambda: "test")
    monkeypatch.setattr(main, "status", dict(owner="test", plan="plus", usage_errors=[]))
    database.init("test")
    now = int(time.time())

    def save(short, week, cards=0, reset=7200):
        def sample(ts, a, b):
            rows = []
            if a is not None:
                rows.append(("primary_window", "5 小时额度", a, now+reset, cards))
            if b is not None:
                rows.append(("secondary_window", "7 天额度", b, now+5*86400, cards))
            database.save(rows, ts, "test")
        sample(now-3600, None if short is None else short+5, None if week is None else week+.3)
        sample(now, short, week)
        return main.state()
    return save


def test_plus_both_windows(account):
    d = account(70, 75)
    assert d["advice"]["title"] == "按预算使用"
    assert round(d["advice"]["daily_budget_pct"], 1) == 15
    assert not d["missing_window"]
    assert "5小时 70%" in summary(d, int(time.time()))[0]
    assert "7天 75%" in summary(d, int(time.time()))[0]


def test_short_limit_first(account):
    d = account(2, 80)
    assert d["windows"][0]["label"] == "5 小时额度"
    assert d["advice"]["title"] == "省流降级模式"
    assert account(2, 80, cards=1)["advice"]["title"] == "最佳用卡时机"
    assert account(0, 80, cards=1, reset=600)["advice"]["title"] == "优先等刷新"


def test_week_first_and_official_zero(account):
    main.add(main.Card(source="local"))
    d = account(85, 1)
    assert d["available_cards"] == 1 and d["official_cards"] == 0
    assert d["windows"][0]["label"] == "7 天额度"
    assert d["advice"]["title"] == "省流降级模式"


def test_switch_and_partial(account):
    account(70, 75)
    d = account(70, None)
    assert len(d["windows"]) == 1 and "7 天" in d["missing_window"]
    assert d["advice"]["title"] == "核对额度"
    main.status["plan"] = "pro"
    d = account(None, 70)
    assert not d["missing_window"] and len(d["windows"]) == 1
    d = account(90, 80)
    assert len(d["windows"]) == 2  # The actual API response takes precedence.

def test_failed_sync_does_not_suggest_spending_a_card(account):
    assert account(0, 75, cards=1)["advice"]["title"] == "最佳用卡时机"
    main.status.update(last_read_ok=False, usage_errors=["订阅暂不可用，可手动校准"])
    d = main.state()
    assert d["advice"]["title"] == "等待读数更新"
    assert d["stale"] and d["advice"]["daily_budget_pct"] is None
    assert all(w["advice"]["title"] == "等待读数更新" for w in d["windows"])


def test_budget_does_not_mask_failed_subscription(monkeypatch):
    from collectors import codex_usage
    from types import SimpleNamespace
    cfg = main.cfg.model_copy(update={"monthly_budget_usd": 20, "offline": False})
    monkeypatch.setattr(codex_usage, "subscription", lambda *_: ([], None))
    monkeypatch.setattr(codex_usage.shutil, "which", lambda _: "npx")
    monkeypatch.setattr(codex_usage.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=b'{"daily":[]}'))
    windows, _, errors, _ = codex_usage.collect(cfg, int(time.time()), {"access_token": "sample"})
    assert not windows and errors


def test_subscription_keeps_valid_windows_with_invalid_cards():
    d = {"rate_limit_reset_credits": "invalid",
         "rate_limit": {"primary_window": {"used_percent": 20, "reset_at": 1000}}}
    assert normalize(d, 10)[0][2:] == (80, 1000, None)


def test_exhausted_week_has_zero_wait(account):
    d = account(60, 0, cards=1)
    assert d["advice"]["hours_to_empty"] == 0
    assert d["windows"][0]["label"] == "7 天额度"


def test_card_batch_uses_a_single_owner(tmp_path, monkeypatch):
    calls = iter(["A", "B", "B", "B"])
    monkeypatch.setattr(database, "DB", tmp_path / "db")
    database.init()
    monkeypatch.setattr(main, "account", lambda: next(calls))
    main.add(main.Card(source="sample", quantity=2))
    with database.connect() as db:
        assert {r["owner"] for r in db.execute("SELECT owner FROM cards")} == {"A"}


def test_cache_expires_and_manual_remains_available(account, monkeypatch):
    account(50, 80)
    monkeypatch.setattr(main.cfg, "interval_minutes", 5)
    with database.connect() as db:
        db.execute("UPDATE snapshots SET ts=ts-1200")
    assert main.state()["stale"]
    manual = main.calibrate(main.Calibration(remaining_pct=90, reset_at=int(time.time())+9000))
    assert not manual["stale"] and manual["windows"][0]["scope"] == "manual"
    assert main.resume()["stale"]
    assert not account(40, 75)["stale"]


def test_tiny_positive_balance_is_not_zero(account):
    data = account(.2, 75)
    assert "<1%" in summary(data, int(time.time()))[0]
    assert advisor.compact_pct(0) == "0%"
    assert advisor.compact_pct(99.9) == ">99%"
    assert advisor.compact_pct(100) == "100%"


@pytest.mark.parametrize("balance, title", [
    (41, "放开用"), (40, "正常使用"), (25, "正常使用"),
    (24, "注意消耗"), (20, "省流降级模式"), (10, "省流降级模式"),
])
def test_early_thresholds(balance, title):
    rec = advisor.advise(balance, 160, 2, 0, True, early_hours=10, applies=True)
    assert rec["title"] == title


@pytest.mark.parametrize("text, fit, expected", [
    ("Plus reset got a bit stuck, but done now. Tomorrow there is another one to celebrate the holidays. Lands by 4pm PST.",
     "unknown", "额度充足，可正常使用"),
    ("Pro reset tomorrow by 4pm PST.", "match", "放开用"),
    ("Reset for everyone tomorrow by 4pm PST.", "match", "放开用"),
    ("Plus only reset tomorrow by 4pm PST.", "other", "省流降级模式"),
    ("Reset for all except Pro tomorrow by 4pm PST.", "other", "省流降级模式"),
    ("Pro 5-hour reset tomorrow by 4pm PST.", "match", "省流降级模式"),
    ("Pro reset tomorrow.", "match", "省流降级模式"),
])
def test_pro_reset_scope(account, monkeypatch, text, fit, expected):
    from datetime import datetime
    now = int(datetime.fromisoformat("2026-12-27T20:00:00+08:00").timestamp())
    clock = [now]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.setattr(main.x_radar, "health", lambda cfg, ts: {"radar_state":"online"})
    main.status.update(plan="pro", last_read_ok=True)
    for ts, pct in [(now-3600, 94.79), (now, 94)]:
        database.save([("primary_window", "7 天额度", pct, now+161*3600, 0)], ts, "test")
    with database.connect() as db:
        db.execute("INSERT INTO x_events(id,source,title,link,published,notice) VALUES('p','Tibo',?,?,?,1)",
                   (text, "https://x.com/thsottiaux/status/123", now-36000))
    d = main.state()
    assert d["tibo_reset"]["fit"] == fit and d["advice"]["title"] == expected
    assert d["windows"][0]["reset_at"] == now+161*3600
    if fit == "unknown":
        assert "84.5%" in d["advice"]["reason"] and "Pro 待确认" == d["tibo_reset"]["audience"]
    if d["tibo_reset"]["at"]:
        clock[0] = now+12*3600
        database.save([("primary_window", "7 天额度", 84, now+161*3600, 0)], clock[0], "test")
        after = main.state()
        assert after["tibo_reset"] is None and after["advice"]["title"] == "省流降级模式"


def test_unconfirmed_never_overrides_shortage():
    for h in (None, -1, 0, 26, 180):
        assert advisor.advise(94, 161, .79, 0, True, early_hours=h)["title"] == "省流降级模式"
    assert advisor.advise(10, 161, 1, 0, True, early_hours=12)["title"] == "省流降级模式"
