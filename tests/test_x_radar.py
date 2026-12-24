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
    cfg = SimpleNamespace(rss_sources={"t":"test"}, offline=False, keywords=["reset"], apprise_urls=["mock"])
    assert x_radar.poll(cfg) == x_radar.poll(cfg) == []
    send.return_value.notify.assert_called_once()
    with database.connect() as db:
        assert db.execute("SELECT count(*) FROM x_events").fetchone()[0] == 1


def test_invalid_feed():
    with pytest.raises(ValueError):
        list(x_radar.parse(b"<html>login</html>","test",[],100))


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
