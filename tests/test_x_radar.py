from email.utils import formatdate
from types import SimpleNamespace
from unittest.mock import MagicMock
import time

import pytest

from collectors import x_radar
from core import database


def rss(title, stamp):
    return f"""<rss version="2.0"><channel><title>fixture</title>
    <item><title>{title}</title><pubDate>{formatdate(stamp)}</pubDate>
    <link>https://x.com/t/status/1234</link></item>
    <item><title>Hello</title></item></channel></rss>""".encode()


@pytest.mark.parametrize("title,notice", [("Will RESET soon",1), ("Quota update",0),
    ("明天将重置额度",1), ("Will offer banked resets",0), ("Already reset",0)])
def test_filter(title,notice):
    rows = list(x_radar.parse(rss(title, 1000), "t", ["reset","quota","额度"], 1010))
    assert len(rows) == 1 and rows[0][-1] == notice and rows[0][-2] == 1000


def test_poll_dedup(tmp_path,monkeypatch):
    monkeypatch.setattr(database,"DB",tmp_path/"test.db")
    database.init()
    feed = MagicMock()
    feed.return_value.__enter__.return_value.iter_bytes.return_value = [
        rss("We will reset soon",time.time())]
    monkeypatch.setattr(x_radar.httpx,"stream",feed)
    send = MagicMock()
    monkeypatch.setattr(x_radar.apprise,"Apprise",send)
    cfg = SimpleNamespace(rss_sources={"t":"test"}, offline=False, interval_minutes=5, keywords=["reset"], apprise_urls=["mock"])
    assert x_radar.poll(cfg) == x_radar.poll(cfg) == []
    send.return_value.notify.assert_called_once()
    with database.connect() as db:
        assert db.execute("SELECT count(*) FROM x_events").fetchone()[0] == 1


def test_invalid_feed():
    with pytest.raises(ValueError):
        list(x_radar.parse(b"<html>login</html>","test",[],100))


@pytest.fixture
def radar(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path/"radar.db")
    database.init()
    monkeypatch.setattr(x_radar, "translate_pending", lambda: None)
    monkeypatch.setattr(x_radar.time, "sleep", lambda seconds: None)
    return SimpleNamespace(rss_sources={"a":"first","b":"second"}, offline=False,
                           interval_minutes=5, keywords=["reset"], apprise_urls=[])


def test_independent_recovery(radar, monkeypatch):
    now = int(time.time())
    calls = []
    def fetch(url):
        calls.append(url)
        if url == "first" and calls.count(url) <= 2:
            raise x_radar.httpx.ReadTimeout("timeout")
        return rss("Reset soon", now)
    monkeypatch.setattr(x_radar, "fetch", fetch)
    x_radar.poll(radar)
    h = x_radar.health(radar, now)
    assert h["radar_state"] == "partial" and h["feeds"][0]["failures"] == 1
    assert calls.count("first") == 2
    x_radar.poll(radar, False)
    assert len(calls) == 3
    monkeypatch.setattr(x_radar.time, "time", lambda: now+65)
    x_radar.poll(radar, False)
    assert calls.count("second") == 1 and len(calls) == 4
    assert x_radar.health(radar, now+65)["radar_state"] == "online"
    with database.connect() as db:
        assert db.execute("SELECT count(*) FROM x_events").fetchone()[0] == 1


def test_outage_keeps_success_and_cache(radar, monkeypatch):
    now = int(time.time())
    monkeypatch.setattr(x_radar, "fetch", lambda url: rss("Reset soon", now))
    x_radar.poll(radar)
    monkeypatch.setattr(x_radar, "fetch", lambda url: b"<html>error</html>")
    x_radar.poll(radar)
    database.init()
    h = x_radar.health(radar, now)
    assert h["radar_state"] == "offline" and all(f["success"] for f in h["feeds"])
    with database.connect() as db:
        assert db.execute("SELECT count(*) FROM x_events").fetchone()[0] == 1
    radar.offline = True
    assert x_radar.health(radar, now)["radar_state"] == "disabled"


def test_rate_limit_and_transient_server(radar, monkeypatch):
    now = int(time.time())
    def http_error(code):
        return x_radar.httpx.HTTPStatusError("status", request=None,
            response=x_radar.httpx.Response(code, headers={"Retry-After":"600"} if code==429 else {}))
    radar.rss_sources = {"a":"first"}
    fetch = MagicMock(side_effect=[http_error(503),rss("Reset soon",now),http_error(429)])
    monkeypatch.setattr(x_radar, "fetch", fetch)
    x_radar.poll(radar)
    assert x_radar.health(radar,now)["radar_state"] == "online"
    x_radar.poll(radar)
    x_radar.poll(radar)
    assert fetch.call_count == 3
    assert x_radar.health(radar,now)["feeds"][0]["retry"] >= now+600


def test_notify_error_is_not_feed_failure(radar, monkeypatch):
    radar.apprise_urls=["mock"]
    monkeypatch.setattr(x_radar,"fetch",lambda url: rss("Reset soon",time.time()))
    notify = MagicMock()
    notify.return_value.notify.return_value = False
    monkeypatch.setattr(x_radar.apprise,"Apprise",notify)
    assert x_radar.poll(radar)
    assert x_radar.health(radar,int(time.time()))["radar_state"] == "online"
    notify.return_value.notify.assert_called_once()


@pytest.mark.parametrize("text,label", [
    ("We will give everyone a banked reset", "赠卡公告"),
    ("Tibo · Bonus reset Banked 1/2", "赠卡公告"),
    ("No banked reset today", "未宣布赠卡"),
    ("How to use a banked reset?", "提及重置卡，待核实"),
    ("Tibo · Bonus reset Done", "疑似赠卡，待核实"),
    ("Sound for my reset button", "未宣布赠卡"),
    ("Back to 100%.", "未宣布赠卡"),
])
def test_gift(text, label):
    assert x_radar.gift_label(text) == label


def test_banked_translation():
    assert x_radar.translate("Tibo · Bonus reset Banked 1/2") == "已发放第 1 张重置卡，共 2 张。"


def test_tibo_next_reset():
    from datetime import datetime
    stamp = int(datetime.fromisoformat("2026-12-19T02:00:00+00:00").timestamp())
    post = dict(link="https://x.com/thsottiaux/status/123", published=stamp,
                title="OK fine. Reset landing tomorrow by 4pm PST.")
    expected = int(datetime.fromisoformat("2026-12-20T08:00:00+08:00").timestamp())
    notice = x_radar.next_reset([post], stamp)
    assert notice["at"] == expected and notice["suffix"] == "前"
    assert not x_radar.next_reset([post], expected)
    assert not x_radar.next_reset([dict(post, title="Reset landed."), post], stamp)
    assert not x_radar.next_reset([dict(post, title="We will give a banked reset tomorrow")], stamp)
    assert not x_radar.next_reset([dict(post, title="Sound for my reset button")], stamp)
    assert x_radar.next_reset([dict(post, title="We will reset soon")], stamp)["at"] is None
    assert x_radar.reset_time("Reset within 30 minutes", stamp) == (stamp+1800, "前")


def test_cross_feed_duplicates(tmp_path, monkeypatch):
    monkeypatch.setattr(database, "DB", tmp_path / "test.db")
    database.init()
    cfg = SimpleNamespace(keywords=["reset"])
    raw = b'''{"profile":{"handle":"thsottiaux"},"fetched_at":"1970-01-01T00:16:40Z",
              "tweets":[{"text":"Reset tomorrow","at":"1970-01-01T00:16:00Z",
              "url":"https://x.com/thsottiaux/status/1234"}]}'''
    assert x_radar.ingest(raw, "json", cfg, 1010)[0][-1] == 1
    assert not x_radar.ingest(rss("Usage reset", 960), "rss", cfg, 1010)
    with pytest.raises(ValueError):
        list(x_radar.parse(raw, "json", cfg.keywords, 9000))


@pytest.mark.parametrize("text, expected, preview", [
    ("Mostly propagated. Second reset landing tomorrow by 4pm PST. Enjoy the holidays.",
     "额度重置预告 12/27 08:00前（北京时间）", True),
    ("How about I reset every single day for a few days. Also, merry Christmas Chubby.",
     "连续重置提议，未确认", False),
    ("Plus reset got a bit stuck, but done now. Tomorrow there is another one to celebrate the holidays. Lands by 4pm PST.",
     "Plus 额度已重置 · 下次重置 12/27 08:00前（北京时间）", True),
    ("Reset landed. We also gave everyone a banked reset.", "额度已重置 · 赠卡公告", False),
    ("We will give a banked reset tomorrow", "赠卡公告", False),
    ("No banked reset today", "本次不赠卡", False),
    ("Maybe we will give a banked reset tomorrow", "提及重置卡，待核实", False),
    ("Tibo · Usage reset Done", "额度已重置", False),
    ("Tibo · Usage reset All propagated.", "额度已重置", False),
    ("Tibo · Bonus reset Banked 1/2", "赠卡公告", False),
    ("Tibo · Usage reset Back to 100%. What will you do this weekend?", "额度已重置", False),
    ("Sound on. Making one for my reset button right now.", "", False),
    ("I will reset my password tomorrow", "", False),
])
def test_event_info(text, expected, preview):
    from datetime import datetime
    stamp = int(datetime.fromisoformat("2026-12-26T06:49:00+08:00").timestamp())
    info = x_radar.event_info(text, stamp)
    assert info["label"] == expected
    assert info["preview"] is preview


def test_wechat_title_and_filter(radar, monkeypatch):
    radar.apprise_urls = ["mock"]
    radar.rss_sources = {"Tibo · 公开动态": "test"}
    monkeypatch.setattr(x_radar, "fetch", lambda url: b"test")
    monkeypatch.setattr(x_radar, "posts", lambda raw, now: [
        ("Sound for my reset button", "", now, "ignore"),
        ("Reset landed. We gave everyone a banked reset.", "", now, "both"),
    ])
    mock = MagicMock()
    monkeypatch.setattr(x_radar.apprise, "Apprise", mock)
    assert not x_radar.poll(radar)
    mock.return_value.notify.assert_called_once()
    sent = mock.return_value.notify.call_args.kwargs
    assert sent["title"] == "额度已重置 · 赠卡公告 · Tibo · 公开动态"
    assert "个人实际到账" in sent["body"]


def test_combined_notice_in_wechat(radar, monkeypatch):
    from datetime import datetime
    now = int(datetime.fromisoformat("2026-12-27T09:21:52+08:00").timestamp())
    monkeypatch.setattr(x_radar.time, "time", lambda: now)
    radar.apprise_urls = ["mock"]
    radar.rss_sources = {"Tibo · 公开动态": "test"}
    text = ("Plus reset got a bit stuck, but done now. Tomorrow there is another one "
            "to celebrate the holidays. Lands by 4pm PST.")
    monkeypatch.setattr(x_radar, "fetch", lambda url: b"sample")
    monkeypatch.setattr(x_radar, "posts", lambda raw, ts: [(text, "https://x.com/thsottiaux/status/123", ts, "123")])
    mock = MagicMock()
    monkeypatch.setattr(x_radar.apprise, "Apprise", mock)
    assert not x_radar.poll(radar)
    assert not x_radar.poll(radar)
    mock.return_value.notify.assert_called_once()
    message = mock.return_value.notify.call_args.kwargs
    assert message["title"].startswith("Plus 额度已重置 · 下次重置 12/28 08:00前（北京时间） · 套餐待确认")
    assert "未宣布赠卡" not in message["title"]
