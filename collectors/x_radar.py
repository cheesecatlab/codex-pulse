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
    if re.search(r"no (?:more |new )?banked|no (?:more |new )?reset cards?|not (?:giving|a banked)|won.t (?:give|add)|不赠送|不发卡", body, re.I):
        return "未宣布赠卡"
    if re.search(r"banked resets?|reset cards?|reset bank|reset into your bank|\bbanked [12]/2|重置卡", body, re.I):
        if re.search(r"give|giving|gave|grant|offer|credit|added|online|activated|land|for you|banked [12]/2|getting|赠送|发放", body, re.I) and not re.search(r"\?|如何|how to", body, re.I):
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

PREVIEW = re.compile(r"\b(?:will|going to|tomorrow|soon|tonight|upcoming|next|later today|lands? by|landing)\b|即将|将于|明天|今晚|稍后", re.I)
RESET = re.compile(r"reset|refresh|重置|刷新", re.I)
CARD = re.compile(r"banked resets?|reset cards?|reset bank|reset into your bank|重置卡", re.I)
TENTATIVE = re.compile(r"\b(how about|might|maybe|could|thinking of|considering|should we|what if)\b|考虑|或许|可能|提议", re.I)
NEGATIVE = re.compile(r"\b(no (?:more |new )?resets?|won['’]t reset|not resetting|cancelled|canceled)\b|不会重置|取消重置|不重置", re.I)
DONE = re.compile(r"back to 100%|resets? (?:has |is )?(?:landed|done|completed)|(?:already|been|just) reset|done now|all done|已(?:完成)?重置|重置完成", re.I)
BEIJING = timezone(timedelta(hours=8))


def reset_time(text, published):
    """相对时间以发帖时间为准，只转换明确的时区或时长。"""
    if not published or published < 0:
        return None, ""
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


PLANS = {"plus": "Plus", "pro": "Pro", "free": "Free", "go": "Go",
         "business": "Business", "enterprise": "Enterprise", "edu": "Edu", "team": "Team"}
PLAN_NAME = re.compile(r"\b(?:(?i:Plus|Pro|Business|Enterprise|Edu)|Free|Go|Team)\b")


def reset_scope(text):
    """Only attribute a future reset to plans named in its own announcement."""
    text = re.sub(r"https?://\S+", "", text)
    names = list(dict.fromkeys(m.lower() for m in PLAN_NAME.findall(text)))
    excluded = re.search(r"\b(?:except|excluding|not(?: for)?|but not)\s+(Plus|Pro|Free|Go|Business|Enterprise|Edu|Team)\b", text, re.I)
    if excluded:
        return "!" + excluded[1].lower()
    if re.search(r"\b(?:except|excluding|only for|not for)\b", text, re.I) and not names:
        return ""
    if names:
        return ",".join(names)
    if re.search(r"\b(?:everyone|all (?:codex )?(?:users|accounts|plans|tiers|subscribers))\b|所有用户|全套餐", text, re.I):
        return "*"
    return ""


def applicability(scope, plan):
    name = (plan or "").lower().split("_")[0]
    label = PLANS.get(name, "套餐")
    if not scope or name not in PLANS:
        return "unknown", label + " 待确认"
    if scope.startswith("!"):
        if name != scope[1:]:
            return "unknown", label + " 待确认"
        return "other", "不含 " + label
    if scope == "*" or name in scope.split(","):
        return "match", "全套餐" if scope == "*" else "含 " + label
    return "other", "仅提及 " + "/".join(PLANS[n] for n in scope.split(","))


def event_info(text, published):
    """同一条动态可同时包含本次结果、下次预告和赠卡消息。"""
    body = re.sub(r"^Tibo · (Usage|Bonus) reset\s*", "", text, flags=re.I)
    body = re.sub(r"https?://\S+", "", body).strip()
    gift = gift_label(text)
    quota = CARD.sub("", body)
    quota = re.sub(r"reset (?:(?:my|your|the|a) )?(?:button|password|settings|device|router)|password reset|重置按钮|重置密码", "", quota, flags=re.I)
    reset = bool(RESET.search(quota))
    usage = text.startswith("Tibo · Usage reset")
    done = bool((usage and re.search(r"\bdone\b|all propagated|and reset\.", quota, re.I))
                or (DONE.search(quota) and (reset or usage or re.search(r"back to 100%", quota, re.I))))
    cancelled = bool(reset and NEGATIVE.search(quota))
    delayed = bool(reset and re.search(r"not (?:yet )?done|hasn['’]t|didn['’]t reset", quota, re.I))
    tentative = bool(TENTATIVE.search(body) or ("?" in body or "？" in body) and not done)
    past, future = "", quota
    if done:
        # “Plus ... done now. Tomorrow there is another one” leaves tomorrow's scope open.
        parts = re.split(r"[.!。！;；]\s*|,\s*(?:and |but )?(?=tomorrow|next reset)", quota)
        for i, part in enumerate(parts):
            if DONE.search(part) or re.search(r"\bdone\b|all propagated", part, re.I):
                past, future = " ".join(parts[:i+1]), " ".join(parts[i+1:])
                break
    at, suffix = reset_time(future, published) if reset else (None, "")
    preview = bool(reset and not tentative and not cancelled and not delayed and (PREVIEW.search(future) or at)
                   and (not done or re.search(r"tomorrow|another|again|next reset|明天|再次", future, re.I)))
    scope = reset_scope(future) if preview else ""
    window = ""
    if preview:
        short = re.search(r"\b(?:5|five)[ -]?hours?\b|5\s*小时", future, re.I)
        week = re.search(r"\b(?:weekly|7[ -]?days?)\b|周额度|7\s*天", future, re.I)
        if bool(short) != bool(week):
            window = "5 小时额度" if short else "7 天额度"
    labels = []
    if cancelled:
        labels.append("暂无重置计划")
    elif delayed:
        labels.append("重置尚未完成")
    elif tentative and reset:
        daily = re.search(r"every (?:single )?day|daily|每天|连续", quota, re.I)
        labels.append("连续重置提议，未确认" if daily else "重置讨论，未确认")
    else:
        if done:
            names = "/".join(dict.fromkeys(PLAN_NAME.findall(past or quota)))
            labels.append((names + " " if names else "") + "额度已重置")
        if preview:
            title = "下次重置" if done else "额度重置预告"
            if window:
                title = window + ("下次重置" if done else "重置预告")
            if scope == "*":
                title = "全套餐" + title
            elif scope.startswith("!"):
                title += "（不含 " + PLANS[scope[1:]] + "）"
            elif scope:
                title = "/".join(PLANS[n] for n in scope.split(",")) + " " + title
            if not at and re.search(r"tomorrow|明天", future, re.I):
                title += "（原帖称明天）"
            if at:
                title += " " + datetime.fromtimestamp(at, BEIJING).strftime("%m/%d %H:%M") + suffix + "（北京时间）"
            labels.append(title)
    if (gift == "赠卡公告" and not tentative) or (
            text.startswith("Tibo · Bonus reset") and re.search(r"confirmed landed", body, re.I)):
        labels.append("赠卡公告")
    elif gift != "未宣布赠卡":
        labels.append("提及重置卡，待核实")
    elif re.search(r"no (?:more |new )?(?:banked|reset cards?)|not giving|不赠送|不发卡", body, re.I):
        labels.append("本次不赠卡")
    return dict(label=" · ".join(labels), scope=scope, window=window, preview=preview, stop=done or cancelled or delayed,
                at=at, suffix=suffix, gift="赠卡公告" in labels)


def next_reset(events, now, plan=None):
    """从新到旧检查预告，遇到已完成的重置就停止回溯。"""
    for event in events:
        if not re.match(r"https://x\.com/thsottiaux/status/\d+", event["link"] or ""):
            continue
        ts = event["published"]
        if not now - 48 * 3600 <= ts <= now:
            continue
        info = event_info(event["title"], ts)
        if info["preview"]:
            if info["at"] and info["at"] <= now:
                return None
            fit, audience = applicability(info["scope"], plan)
            return dict(at=info["at"], suffix=info["suffix"], link=event["link"], published=ts,
                        fit=fit, audience=audience, window=info["window"])
        if info["stop"]:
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
        notice = event_info(text, published)["preview"]
        yield uid, source, text[:3000], link, published, int(notice)
    if not usable:
        raise ValueError("empty")


def ingest(raw, source, cfg, now):
    new = []
    with connect() as db:
        for row in parse(raw, source, cfg.keywords, now):
            if db.execute("INSERT OR IGNORE INTO x_events(id,source,title,link,published,notice) VALUES(?,?,?,?,?,?)", row).rowcount:
                if not row[4] or row[4] >= now - 48 * 3600:
                    info = event_info(row[2], row[4])
                    if not info["label"] and (source.startswith("Tibo") or "x.com/thsottiaux/status/" in row[3]):
                        continue
                    title = info["label"] or "订阅动态"
                    if info["preview"] and not info["scope"]:
                        title += " · 套餐待确认"
                    new.append(row)
                    for url in getattr(cfg, "apprise_urls", ()):
                        alerts.enqueue(db, url, "post", row[0], title + " · " + source,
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
                info = event_info(text, published)
                body = zh or text
                if info["gift"]:
                    body = "赠卡公告，请核对适用套餐和个人实际到账情况。\n" + body
                if info["preview"] and info["at"]:
                    body = info["label"] + "\n" + body
                for url in cfg.apprise_urls:
                    key = alerts.message_id(url, None, "post", uid)
                    db.execute("UPDATE notifications SET body=? WHERE id=?", (body + "\n" + link, key))
    return alerts.deliver(cfg, int(time.time()), owner)
