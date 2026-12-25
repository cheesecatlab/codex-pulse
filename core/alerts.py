"""Durable, per-destination notification delivery. Never persist a SendKey in the queue."""
import hashlib
from datetime import datetime

import apprise

from core.database import connect

OPTIONS = ("alert_low", "alert_reset", "alert_card")
DELAYS = (60, 300, 900)


def target(url):
    return hashlib.sha256(url.encode()).hexdigest()


def message_id(url, owner, kind, key):
    return target(f"{target(url)}:{owner}:{kind}:{key}")


def enqueue(db, url, kind, key, title, body, now, expires, owner=None):
    dest = target(url)
    uid = message_id(url, owner, kind, key)
    db.execute("""INSERT OR IGNORE INTO notifications
        (id,destination,kind,owner,title,body,expires,due) VALUES(?,?,?,?,?,?,?,?)""",
        (uid, dest, kind, owner, title, body, expires, now))


def personal(cfg, owner, now, windows=()):
    if cfg.offline:
        return
    urls = [u for u in cfg.apprise_urls if u.startswith("schan://")]
    if not urls or not any(getattr(cfg, k) for k in OPTIONS):
        return
    with connect() as db:
        for scope, label, pct, reset, _ in windows:
            if scope in ("budget", "manual") or reset <= now:
                continue
            previous = db.execute("""SELECT remaining_pct,reset_at FROM snapshots
                WHERE owner=? AND scope=? AND label=? AND ts<? ORDER BY ts DESC LIMIT 1""",
                (owner, scope, label, now)).fetchone()
            level = next((n for n in (5, 10, 20) if pct <= n), None)
            key = f"{scope}:{label}:{reset}"
            if previous and previous["reset_at"] > now and abs(previous["reset_at"]-reset) <= 3:
                # Some services return a relative countdown rounded to whole seconds.
                key = f"{scope}:{label}:{previous['reset_at']}"
            for url in urls:
                if cfg.alert_low and level:
                    # Supersede pending, less urgent thresholds for this window.
                    for threshold in (20, 10, 5):
                        if threshold > level:
                            old = message_id(url, owner, "alert_low", f"{key}:{threshold}")
                            db.execute("UPDATE notifications SET done=1 WHERE id=?", (old,))
                    enqueue(db, url, "alert_low", f"{key}:{level}", "Codex Pulse · 额度不足",
                            f"{label}剩余 {pct:g}%，已到 {level}% 提醒线。", now, reset, owner)
                if (cfg.alert_reset and previous and previous["reset_at"] <= now
                        and now - previous["reset_at"] <= 86400 and pct > previous["remaining_pct"]):
                    enqueue(db, url, "alert_reset", key, "Codex Pulse · 额度恢复",
                            f"{label}已刷新，当前剩余 {pct:g}%。", now, min(reset, now+3600), owner)
        if cfg.alert_card:
            rows = db.execute("""SELECT DISTINCT expires_at FROM cards
                WHERE owner=? AND used_at IS NULL AND removed_at IS NULL
                AND expires_at>? AND expires_at<=?""", (owner, now, now+86400))
            for row in rows:
                end = row["expires_at"]
                for url in urls:
                    enqueue(db, url, "alert_card", end, "Codex Pulse · 重置卡即将到期",
                            "",
                            now, end, owner)


def deliver(cfg, now, owner=None):
    if cfg.offline:
        return []
    with connect() as db:
        db.execute("DELETE FROM notifications WHERE expires<=?", (now,))
        rows = db.execute("""SELECT * FROM notifications WHERE done=0 AND due<=?
            AND (owner IS NULL OR owner=?) ORDER BY due LIMIT 20""", (now, owner)).fetchall()
    for row in rows:
        url = next((u for u in cfg.apprise_urls if target(u) == row["destination"]), None)
        kind = row["kind"]
        if kind != "post" and not getattr(cfg, kind, False):
            url = None
        body = row["body"]
        if kind == "alert_card":
            with connect() as db:
                count = db.execute("""SELECT count(*) FROM cards WHERE owner=? AND expires_at=?
                    AND used_at IS NULL AND removed_at IS NULL""", (owner, row["expires"])).fetchone()[0]
            if not count:
                url = None
            when = datetime.fromtimestamp(row["expires"]).strftime("%m/%d %H:%M")
            body = f"台账中有 {count} 张未使用的重置卡将在 {when} 到期，请核对官方状态。"
        ok = False
        if url:
            try:
                sender = apprise.Apprise()
                ok = bool(sender.add(url) and sender.notify(title=row["title"], body=body))
            except Exception:
                # Provider exceptions can contain the secret URL.
                ok = False
        attempt = row["attempts"]
        with connect() as db:
            if not url or ok:
                db.execute("UPDATE notifications SET done=1 WHERE id=?", (row["id"],))
            else:
                delay = DELAYS[attempt] if attempt < len(DELAYS) else 0
                db.execute("UPDATE notifications SET attempts=attempts+1,due=?,done=? WHERE id=?",
                           (now+delay, 0 if delay else -1, row["id"]))
    with connect() as db:
        failed = db.execute("""SELECT DISTINCT done FROM notifications WHERE attempts>0 AND done!=1
            AND (owner IS NULL OR owner=?)""", (owner,)).fetchall()
    return ["推送失败，等待自动重试" if r[0] == 0 else "推送重试已用尽，请检查通知设置" for r in failed]
