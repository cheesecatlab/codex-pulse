from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

import main
from collectors import x_radar
from core import alerts, database


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path / "queue.db")
    database.init()
    cfg = main.cfg.model_copy(update=dict(offline=False, rss_sources={}, alert_low=True,
        alert_reset=True, alert_card=True, apprise_urls=["schan://SCT12345T" + "a"*32, "windows://"]))
    monkeypatch.setattr(main, "cfg", cfg)
    monkeypatch.setattr(main, "DATA", tmp_path)
    sender = MagicMock()
    sender.notify.return_value = True
    monkeypatch.setattr(alerts.apprise, "Apprise", lambda: sender)
    return cfg, sender


def sample(cfg, now, pct, end=9000, scope="primary_window"):
    rows = [(scope, "5 小时额度", pct, end, 0)]
    database.save(rows, now, "a")
    alerts.personal(cfg, "a", now, rows)
    alerts.deliver(cfg, now, "a")


def test_low_and_recovery(settings):
    cfg, sender = settings
    for t, pct in enumerate([60, 20, 19, 10, 9, 5, 0], start=100):
        sample(cfg, t, pct)
    assert sender.notify.call_count == 3
    sample(cfg, 200, 31)
    sample(cfg, 201, 19)
    assert sender.notify.call_count == 3
    sample(cfg, 9001, 99, 18000)
    sample(cfg, 9002, 97, 18000)
    assert sender.notify.call_count == 4
    assert "恢复" in sender.notify.call_args.kwargs["title"]
    sample(cfg, 9003, 3, 18000)
    assert sender.notify.call_count == 5
    assert "5%" in sender.notify.call_args.kwargs["body"]
    assert all(c.args[0].startswith("schan://") for c in sender.add.call_args_list)


def test_skip_non_subscription_and_disabled(settings):
    cfg, sender = settings
    sample(cfg, 100, 0, scope="manual")
    sample(cfg, 101, 0, scope="budget")
    cfg.alert_low = cfg.alert_reset = False
    sample(cfg, 102, 0)
    sample(cfg, 9001, 100, 18000)
    sender.notify.assert_not_called()


def test_retry_persisted_without_new_events(settings):
    cfg, sender = settings
    cfg.apprise_urls.pop()
    sender.notify.side_effect = [False, OSError(), True]
    with database.connect() as db:
        alerts.enqueue(db, cfg.apprise_urls[0], "post", "post1", "消息", "内容", 100, 10000)
    assert alerts.deliver(cfg, 100)
    database.init()
    assert alerts.deliver(cfg, 159)
    assert sender.notify.call_count == 1
    assert alerts.deliver(cfg, 160)
    assert alerts.deliver(cfg, 459)
    assert not alerts.deliver(cfg, 460)
    assert not alerts.deliver(cfg, 2000)
    assert sender.notify.call_count == 3


def test_public_retry_without_fetch_and_per_destination(settings, monkeypatch):
    cfg, sender = settings
    sender.notify.side_effect = [True, False, True]
    with database.connect() as db:
        for url in cfg.apprise_urls:
            alerts.enqueue(db, url, "post", "one", "动态", "内容", 100, 300)
    monkeypatch.setattr(x_radar.time, "time", lambda: 100)
    assert x_radar.poll(cfg, False)
    monkeypatch.setattr(x_radar.time, "time", lambda: 161)
    assert not x_radar.poll(cfg, False)
    assert sender.notify.call_count == 3
    assert sender.add.call_args_list[1] == sender.add.call_args_list[2]


def test_retry_limit_and_account(settings):
    cfg, sender = settings
    sender.notify.return_value = False
    sample(cfg, 100, 4)
    alerts.deliver(cfg, 160, "b")
    assert sender.notify.call_count == 1
    for t in (160, 460, 1360, 3000):
        assert alerts.deliver(cfg, t, "a")
    assert sender.notify.call_count == 4
    assert not alerts.deliver(cfg, 9001, "a")


def test_card_expiration_and_consumed_retry(settings):
    cfg, sender = settings
    with database.connect() as db:
        db.executemany("INSERT INTO cards(source,created_at,owner,expires_at,used_at,removed_at) VALUES('test',0,?,?,?,?)",
            [('a', 90000, None, None), ('a', 90000, None, None), ('a', None, None, None),
             ('b', 5000, None, None), ('a', 200, None, None), ('a', 5000, 5, None), ('a', 5000, None, 6)])
    alerts.personal(cfg, "a", 3599)
    alerts.deliver(cfg, 3599, "a")
    sender.notify.assert_not_called()
    sender.notify.return_value = False
    alerts.personal(cfg, "a", 3600)
    alerts.deliver(cfg, 3600, "a")
    assert "2 张" in sender.notify.call_args.kwargs["body"]
    with database.connect() as db:
        db.execute("UPDATE cards SET used_at=3650 WHERE expires_at=90000")
    alerts.deliver(cfg, 3660, "a")
    sender.notify.assert_called_once()


def test_settings_keep_key_and_clear_pending(settings, monkeypatch):
    cfg, sender = settings
    monkeypatch.setattr(main, "state", lambda: {})
    old = cfg.apprise_urls[0]
    sender.notify.return_value = False
    sample(cfg, 1, 2)
    main.wechat({"reminders":{"alert_low":False}})
    assert old in cfg.apprise_urls and not cfg.alert_low
    with pytest.raises(HTTPException):
        main.wechat({"reminders":{"alert_low":"yes"}})
    main.wechat({"sendkey":""})
    assert cfg.apprise_urls == ["windows://"]
    assert not any(getattr(cfg, key) for key in alerts.OPTIONS)
    alerts.deliver(cfg, 70, "a")
    sender.notify.assert_called_once()


def test_new_alert_supersedes_pending_and_expired(settings):
    cfg, sender = settings
    sender.notify.return_value = False
    sample(cfg, 100, 20)
    sample(cfg, 110, 5)
    sender.notify.return_value = True
    alerts.deliver(cfg, 160, "a")
    assert sender.notify.call_count == 2
    alerts.deliver(cfg, 170, "a")
    assert sender.notify.call_count == 3
    assert "5%" in sender.notify.call_args.kwargs["body"]


def test_card_cancel_and_unbound_destination(settings, monkeypatch):
    cfg, sender = settings
    monkeypatch.setattr(main, "state", lambda: {})
    with database.connect() as db:
        db.execute("INSERT INTO cards(source,created_at,owner,expires_at) VALUES('test',0,'a',300)")
    alerts.personal(cfg, "a", 100)
    main.wechat({"sendkey": "SCT12345T" + "b"*32})
    alerts.deliver(cfg, 101, "a")
    sender.notify.assert_not_called()
    alerts.personal(cfg, "a", 102)
    alerts.deliver(cfg, 301, "a")
    sender.notify.assert_not_called()


def test_fresh_post_retry_with_duplicate_feed(settings, monkeypatch):
    cfg, sender = settings
    cfg.apprise_urls.pop()
    cfg.rss_sources = {"test": "https://example.invalid"}
    cfg.keywords = ["reset"]
    sender.notify.side_effect = [False, True]
    monkeypatch.setattr(x_radar, "translate_pending", lambda: None)
    monkeypatch.setattr(x_radar, "fetch", lambda url: b"sample")
    monkeypatch.setattr(x_radar, "posts", lambda raw, now: [("reset", "", 100, "uid")])
    monkeypatch.setattr(x_radar.time, "time", lambda: 100)
    assert x_radar.poll(cfg)
    monkeypatch.setattr(x_radar.time, "time", lambda: 160)
    assert not x_radar.poll(cfg)
    assert not x_radar.poll(cfg)
    assert sender.notify.call_count == 2
