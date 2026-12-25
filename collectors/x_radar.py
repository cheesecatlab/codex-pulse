import calendar
import hashlib
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import parsedate_to_datetime
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import apprise
import feedparser
import httpx

from core.database import connect
from core import alerts


def gift_label(text):
    """只判断公告语义，来源标题和个人到账情况分开处理。"""
    body = re.sub(r"^Tibo · (Usage|Bonus) reset\s*", "", text, flags=re.I)
    if re.search(r"no (?:more |new )?banked|not (?:giving|a banked)|won.t (?:give|add)|不赠送|不发卡", body, re.I):
        return "未宣布赠卡"
    if re.search(r"banked resets?|reset bank|reset into your bank|\bbanked [12]/2|重置卡", body, re.I):
        if re.search(r"give|giving|grant|credit|added|online|activated|land|for you|banked [12]/2|getting|赠送|发放", body, re.I) and not re.search(r"\?|如何|how to", body, re.I):
            return "赠卡公告"
        return "提及重置卡，待核实"
    if text.startswith("Tibo · Bonus reset"):
        return "疑似赠卡，待核实"
    return "未宣布赠卡"


def translate(text):
    clean = re.sub(r"^Tibo · (Usage|Bonus) reset\s*|https?://\S+", "", text).strip()
    numbered = re.search(r"\bBanked (\d+)/(\d+)$", clean, re.I)
    if numbered:
        return f"已发放第 {numbered[1]} 张重置卡，共 {numbered[2]} 张。"
    clean = re.sub(r"usage limits?", "使用额度", clean, flags=re.I)
    clean = re.sub(r"banked resets?", "重置卡", clean, flags=re.I)
    clean = re.sub(r"reset landing|reset lands", "额度将重置", clean, flags=re.I)
    try:
        r = httpx.get("https://translate.googleapis.com/translate_a/single",
                      params=dict(client="gtx", sl="en", tl="zh-CN", dt="t", q=clean), timeout=6)
        return "".join(x[0] for x in r.raise_for_status().json()[0] if x[0]).strip() or None
    except (httpx.HTTPError, ValueError, IndexError, KeyError, TypeError):
        return None


def translate_pending(limit=8):
    # 仅翻译 Tibo 公开帖子，在数据库事务外联网，避免阻塞台账写入。
    with connect() as db:
        rows = db.execute("""SELECT id,title FROM x_events WHERE zh IS NULL
            AND link LIKE 'https://x.com/thsottiaux/status/%'
            ORDER BY published DESC LIMIT ?""", (limit,)).fetchall()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(translate, [r["title"] for r in rows]))
    with connect() as db:
        db.executemany("UPDATE x_events SET zh=? WHERE id=?",
                       [(zh, r["id"]) for r, zh in zip(rows, results) if zh])

PREVIEW = re.compile(r"will|going to|tomorrow|soon|tonight|upcoming|next |later today|lands? by|landing|即将|将于|明天|今晚|稍后", re.I)
RESET = re.compile(r"reset|refresh|重置|刷新", re.I)
EXCLUDE = re.compile(r"banked|credit|won.t|not |no reset|already|back to 100%|reset (landed|is done)|重置卡|不会|已重置", re.I)


def reset_time(text, published):
    """相对时间以发帖时间为准，只转换明确的时区或时长。"""
    relative = re.search(r"\b(in|within|over) (?:the )?(next )?(\d{1,3}|an?|one) (hours?|minutes?)\b", text, re.I)
    if relative:
        amount = int(relative[3]) if relative[3].isdigit() else 1
        seconds = amount * (60 if relative[4].lower().startswith("m") else 3600)
        return published + seconds, "前" if relative[2] or relative[1].lower() != "in" else "左右"
    match = re.search(r"\b(by|at|before|around)?\s*(\d{1,2})(?::([0-5]\d))?\s*(am|pm)?\s*(PST|PDT|PT|UTC|GMT)\b", text, re.I)
    if not match:
        return None, ""
    hour = int(match[2])
    if hour > 23 or (match[4] and not 1 <= hour <= 12):
        return None, ""
    if match[4]:
        hour = hour % 12 + 12 * (match[4].lower() == "pm")
    zone = match[5].upper()
    tz = (ZoneInfo("America/Los_Angeles") if zone == "PT" else
          timezone(timedelta(hours={"PST": -8, "PDT": -7}.get(zone, 0))))
    day = datetime.fromtimestamp(published, tz)
    if "tomorrow" in text.lower():
        day += timedelta(days=1)
    at = day.replace(hour=hour, minute=int(match[3] or 0), second=0, microsecond=0)
    suffix = {"by": "前", "before": "前", "around": "左右"}.get((match[1] or "").lower(), "")
    return int(at.timestamp()), suffix


def next_reset(events, now):
    """从新到旧检查预告，遇到已完成的重置就停止回溯。"""
    for event in events:
        if not re.match(r"https://x\.com/thsottiaux/status/\d+", event["link"] or ""):
            continue
        ts = event["published"]
        if not now - 48 * 3600 <= ts <= now:
            continue
        text = re.sub(r"^Tibo · (Usage|Bonus) reset\s*", "", event["title"])
        if re.search(r"banked|reset bank|reset button|credit|重置卡", text, re.I):
            continue
        at, suffix = reset_time(text, ts)
        if RESET.search(text) and (PREVIEW.search(text) or at) and not EXCLUDE.search(text) and "?" not in text:
            if at and at <= now:
                return None
            return dict(at=at, suffix=suffix, link=event["link"], published=ts)
        if re.search(r"back to 100%|reset (landed|is done|completed)|have been reset|no reset|cancelled", text, re.I):
            return None
    return None


def posts(raw, now):
    if raw.lstrip().startswith(b"{"):
        feed = json.loads(raw)
        fetched = datetime.fromisoformat(feed["fetched_at"].replace("Z", "+00:00")).timestamp()
        if feed["profile"]["handle"] != "thsottiaux":
            raise ValueError("account")
        if feed.get("stale") or not -300 <= now - fetched <= 7200:
            raise ValueError("stale")
        for post in feed["tweets"]:
            if not isinstance(post, dict) or not isinstance(post.get("text"), str):
                continue
            url = str(post.get("url", ""))
            if not re.fullmatch(r"https://x\.com/thsottiaux/status/[0-9]+", url):
                continue
            try:
                stamp = datetime.fromisoformat(str(post.get("at", "")).replace("Z", "+00:00"))
                published = int(stamp.timestamp())
            except (ValueError, OSError, OverflowError):
                continue
            yield post["text"], url, published, url
        return
    # Only bytes go to feedparser: never let a response become a path or URL.
    feed = feedparser.parse(raw)
    if not feed.version or not feed.entries:
        raise ValueError("RSS")
    for item in feed.entries:
        title, summary = item.get("title", ""), item.get("summary", "")
        combined = summary if title in summary else title + " " + summary
        text = html.unescape(re.sub("<[^>]*>", " ", combined))
        text = " ".join(text.split())
        stamp = item.get("published_parsed") or item.get("updated_parsed")
        published = calendar.timegm(stamp) if stamp else 0
        yield text, item.get("link", ""), published, item.get("id")


def parse(raw, source, keywords, now):
    usable = False
    for text, link, published, guid in posts(raw, now):
        if not text.strip() or published > now + 300:
            continue
        usable = True
        if not any(k.strip() and k.strip().casefold() in text.casefold() for k in keywords):
            continue
        if not link.lower().startswith(("http://", "https://")):
            link = ""
        post = re.search(r"/status/(\d+)", link)
        key = post[1] if post else guid or link or text
        uid = hashlib.sha256(key.encode()).hexdigest()
        notice = bool(RESET.search(text) and PREVIEW.search(text) and not EXCLUDE.search(text)
                      and "?" not in text and "？" not in text)
        yield uid, source, text[:3000], link, published, int(notice)
    if not usable:
        raise ValueError("empty")


def ingest(raw, source, cfg, now):
    new = []
    with connect() as db:
        for row in parse(raw, source, cfg.keywords, now):
            if db.execute("INSERT OR IGNORE INTO x_events(id,source,title,link,published,notice) VALUES(?,?,?,?,?,?)", row).rowcount:
                if not row[4] or row[4] >= now - 48 * 3600:
                    new.append(row)
                    for url in getattr(cfg, "apprise_urls", ()):
                        alerts.enqueue(db, url, "post", row[0], source + " · " + gift_label(row[2]),
                                       row[2] + "\n" + row[3], now, (row[4] or now) + 48*3600)
    return new


def feed_key(url):
    # 私有订阅 URL 可能包含令牌，诊断记录仅保存摘要。
    return hashlib.sha256(url.encode()).hexdigest()


def health(cfg, now):
    if cfg.offline or not cfg.rss_sources:
        return {"radar_state": "disabled", "feeds": [], "radar_errors": [], "checked_at": None}
    feeds = []
    with connect() as db:
        for name, url in cfg.rss_sources.items():
            row = db.execute("SELECT * FROM feed_health WHERE key=?", (feed_key(url),)).fetchone()
            item = dict(name=name, checked=None, success=None, retry=0, error="", failures=0)
            if row:
                item.update(dict(row))
                item.pop("key")
                if not item["error"] and now - item["checked"] > cfg.interval_minutes*60 + 120:
                    item["error"] = "等待重新检查"
            feeds.append(item)
    good = [f for f in feeds if f["checked"] and not f["error"]]
    if len(good) == len(feeds):
        state = "online"
    elif good:
        state = "partial"
    elif any(not f["checked"] for f in feeds):
        state = "checking"
    else:
        state = "offline"
    return dict(radar_state=state, feeds=feeds, checked_at=max(f["checked"] or 0 for f in feeds),
                radar_errors=[f"{f['name']} · {f['error']}" for f in feeds if f["error"]])


def retry_delay(header, now):
    try:
        return int(header) if header.isdigit() else int(parsedate_to_datetime(header).timestamp()-now)
    except (ValueError, TypeError, OverflowError, OSError):
        return 0


def fetch(url):
    with httpx.stream("GET", url, follow_redirects=True, timeout=8) as response:
        response.raise_for_status()
        raw = bytearray()
        start = time.monotonic()
        for chunk in response.iter_bytes():
            if time.monotonic() - start > 15:
                raise httpx.ReadTimeout("feed timeout")
            raw.extend(chunk)
            if len(raw) > 2_000_000:
                raise ValueError("large")
        return bytes(raw)


def check_source(source, url, cfg, failures):
    error, delay, new = "", 0, []
    for attempt in range(2):
        try:
            new = ingest(fetch(url), source, cfg, int(time.time()))
            error = ""
            break
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            error = f"HTTP {code}"
            delay = retry_delay(exc.response.headers.get("Retry-After", ""), time.time())
            if delay > 0 or code not in (408, 500, 502, 503, 504):
                break
        except httpx.TimeoutException:
            error = "连接超时"
        except httpx.TransportError:
            error = "网络连接失败"
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError, httpx.HTTPError) as exc:
            error = {"stale":"上游缓存过期", "account":"账号不符", "empty":"内容为空",
                     "large":"响应过大"}.get(str(exc), "订阅格式异常")
            break
        if not attempt:
            time.sleep(1)
    now = int(time.time())
    failures = failures+1 if error else 0
    # 失败来源单独退避，不拖慢正常来源，不提前重试限流请求。
    retry = now + max(delay, min(60 * 2**min(failures-1, 4), 900)) if error else 0
    with connect() as db:
        db.execute("""INSERT INTO feed_health VALUES(?,?,?,?,?,?)
            ON CONFLICT(key) DO UPDATE SET checked=excluded.checked,
            success=COALESCE(excluded.success,feed_health.success), failures=excluded.failures,
            retry=excluded.retry, error=excluded.error""",
            (feed_key(url), now, None if error else now, failures, retry, error))
    return new


def poll(cfg, force=True, owner=None):
    now = int(time.time())
    feeds = health(cfg, now)["feeds"]
    due = [f for f in feeds if (now >= f["retry"] if f["retry"] else
            force or not f["checked"] or now-f["checked"] >= cfg.interval_minutes*60)]
    if not due:
        return alerts.deliver(cfg, now, owner)
    fresh = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(check_source, f["name"], cfg.rss_sources[f["name"]], cfg,
                            f["failures"]) for f in due]
        for future in as_completed(jobs):
            fresh.extend(future.result())
    if fresh or any(not f["error"] for f in health(cfg, int(time.time()))["feeds"]):
        translate_pending()
    if fresh and cfg.apprise_urls:
        with connect() as db:
            for uid, source, text, link, published, _ in fresh:
                zh = db.execute("SELECT zh FROM x_events WHERE id=?", (uid,)).fetchone()[0]
                upcoming = next_reset([dict(link=link, title=text, published=published)], int(time.time()))
                body = zh or text
                if upcoming and upcoming["at"]:
                    local = datetime.fromtimestamp(upcoming["at"]).strftime("%m/%d %H:%M")
                    body = f"Tibo 重置预告（电脑本地时间）{local}{upcoming['suffix']}\n" + body
                for url in cfg.apprise_urls:
                    key = alerts.message_id(url, None, "post", uid)
                    db.execute("UPDATE notifications SET body=? WHERE id=?", (body + "\n" + link, key))
    return alerts.deliver(cfg, int(time.time()), owner)
