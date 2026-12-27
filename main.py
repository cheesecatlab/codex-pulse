import re
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
import yaml
from contextlib import asynccontextmanager
from datetime import datetime
from threading import Lock

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from collectors import codex_usage, x_radar
from core import advisor, alerts, database, login
from core.config import DATA, ROOT, load

cfg = load()
usage_lock, radar_lock = Lock(), Lock()
status = {"usage_errors": ["正在采集"], "notification_errors": [], "details": None}


def account():
    return codex_usage.owner({} if cfg.offline else codex_usage.credentials())


def refresh_usage(*, after_login=False):
    if not usage_lock.acquire(blocking=after_login):
        return
    try:
        now = int(time.time())
        tokens = {} if cfg.offline else codex_usage.credentials()
        owner = codex_usage.owner(tokens)
        windows, details, errors, plan = codex_usage.collect(cfg, now, tokens)
        if windows:
            database.save(windows, now, owner)
            alerts.personal(cfg, owner, now, windows)
            if after_login and windows[0][0] != "budget":
                with database.connect() as db:
                    db.execute("DELETE FROM snapshots WHERE scope='manual' AND owner=?", (owner,))
        status.update(usage_errors=errors, details=details, plan=plan, owner=owner,
                      last_read_ok=bool(windows))
    finally:
        usage_lock.release()


def refresh_radar(force=True):
    if not radar_lock.acquire(False):
        return
    try:
        owner = account()
        alerts.personal(cfg, owner, int(time.time()))
        status["notification_errors"] = x_radar.poll(cfg, force, owner)
    finally:
        radar_lock.release()


def sync_login():
    if not cfg.offline and not login.lock.locked() and status.get("owner") != account():
        refresh_usage()


@asynccontextmanager
async def lifespan(app):
    database.init(account())
    scheduler = BackgroundScheduler()
    scheduler.add_job(sync_login, "interval", seconds=15, max_instances=1)
    scheduler.add_job(refresh_usage, "interval", minutes=cfg.interval_minutes,
                      next_run_time=datetime.now(), coalesce=True, max_instances=1)
    scheduler.add_job(refresh_radar, "interval", seconds=15, args=[False],
                      next_run_time=datetime.now(), coalesce=True, max_instances=1)
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if (origin and origin != "http://" + request.headers.get("host", "")) or (
            request.method == "POST" and request.headers.get("x-pulse") != "1"):
        return JSONResponse({"detail": "禁止跨站访问"}, 403)
    response = await call_next(request)
    response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                             "Referrer-Policy": "no-referrer"})
    return response


@app.get("/")
@app.get("/web/index.html")
def index():
    return FileResponse(ROOT / "web/index.html")


def login_complete():
    if not codex_usage.credentials():
        return "请在看板查看登录帮助"
    refresh_usage(after_login=True)
    return "登录已过期，请重试" if "订阅登录已过期" in status["usage_errors"] else ""


class LoginRequest(BaseModel):
    download: bool = False


@app.post("/api/login")
def start_login(body: LoginRequest):
    if cfg.offline:
        raise HTTPException(409, "离线模式下不能登录")
    try:
        login.start(login_complete, body.download)
    except (ValueError, OSError, RuntimeError) as exc:
        raise HTTPException(409, "请确认下载组件，或先安装 Codex CLI") from exc
    return state()


@app.get("/api/status")
def state():
    now = int(time.time())
    owner = account()
    public = status.copy()
    public.setdefault("usage_errors", [])
    public.update(x_radar.health(cfg, now))
    same_owner = public.pop("owner", None) == owner
    fresh = public.pop("last_read_ok", True) and same_owner
    if not same_owner:
        public.update(plan=None, details=None, usage_errors=["正在同步当前账号，可点击立即刷新"])
    with database.connect() as db:
        cards = [dict(r) for r in db.execute("SELECT id,source,created_at,expires_at,used_at,removed_at FROM cards WHERE owner=? ORDER BY id DESC", (owner,))]
        active = [c for c in cards if not c["used_at"] and not c["removed_at"]
                  and (c["expires_at"] or now+1) > now]
        events = [dict(r) for r in db.execute("SELECT * FROM x_events ORDER BY published DESC LIMIT 30")]
        for event in events:
            info = x_radar.event_info(event["title"], event["published"])
            event.update(gift_label=info["label"] or "相关动态", notice=info["preview"], gift=info["gift"])
        upcoming = x_radar.next_reset(events, now, public.get("plan")) if public["radar_state"] != "disabled" else None
        notice = bool(upcoming and upcoming["fit"] != "other" and public["radar_state"] == "online")
        early = (upcoming["at"] - now) / 3600 if notice and upcoming["at"] else None
        # 校准覆盖自动窗口，超时后自动恢复。自动读数仍在后台更新。
        manual = db.execute("""SELECT * FROM snapshots WHERE scope='manual' AND owner=?
                            ORDER BY id DESC LIMIT 1""", (owner,)).fetchone()
        auto = db.execute("""SELECT * FROM snapshots WHERE scope!='manual' AND owner=?
            AND ts=(SELECT max(ts) FROM snapshots WHERE scope!='manual' AND owner=?)
            AND reset_at>? ORDER BY id DESC""", (owner, owner, now)).fetchall()
        if auto and auto[0]["scope"] == "budget" and (owner != "local" or not cfg.monthly_budget_usd):
            auto = []
        official = auto[0]["official_cards"] if auto else None
        rows = [manual] if manual and manual["reset_at"] > now else auto
        # An expired refresh must not produce live recommendations from old samples.
        stale = bool(rows and rows[0]["scope"] != "manual" and (
            not fresh or now - rows[0]["ts"] > cfg.interval_minutes * 120 + 60))
        windows = []
        for row in rows:
            w = dict(row)
            w.pop("owner")
            history = db.execute("""SELECT * FROM snapshots WHERE scope=? AND ts>=? AND owner=?
                                  AND label=? ORDER BY id DESC""", (w["scope"], now - 86400, owner, w["label"])).fetchall()
            rate = advisor.burn_rate(history)
            hours = (w["reset_at"] - now) / 3600
            pct = w["remaining_pct"]
            eta = pct / rate if rate else 0 if pct == 0 else None
            usable = sum(not c["expires_at"] or c["expires_at"] > now + (eta or 0) * 3600
                         for c in active)
            count = usable if official is None else official
            budget = w["scope"] == "budget"
            eligible = (notice and not stale and w["scope"] not in ("manual", "budget") and pct > 0
                        and (not upcoming["window"] or upcoming["window"] == w["label"]))
            rec = advisor.advise(pct, hours, rate, 0 if budget else count, eligible,
                                 early_hours=early if eligible else None,
                                 applies=eligible and upcoming["fit"] == "match")
            if budget:
                if rec["title"] == "按预算使用":
                    rec["reason"] = f"距本月预算刷新还有 {hours / 24:.1f} 天。"
                if rec["title"] == "省流降级模式":
                    rec["action"] = "控制 API 调用费用，按本月剩余预算安排任务。"
            w.update(burn_rate_per_hour=rate, hours_to_reset=hours, advice=rec)
            windows.append(w)
    pending = login.lock.locked()
    needs_login = not cfg.offline and (owner == "local" or "订阅登录已过期" in public["usage_errors"])
    if (needs_login and not (windows and windows[0]["scope"] == "budget")) or pending:
        download = not login.executable()
        public["login"] = dict(busy=pending, download=download, supported=bool(login.asset or not download),
                               message=login.message or ("登录已过期" if owner != "local" else "登录后自动显示套餐和额度"))
    note, missing = advisor.plan_info(public.get("plan"), windows)
    public.update(plan_note=note, missing_window=missing)
    advisor.prioritize(windows, missing)
    if stale:
        for w in windows:
            w["advice"] = dict(title="等待读数更新", reason="当前显示上次成功读取的余额。",
                               action="请刷新确认最新额度后再决定是否用卡或开始大任务。",
                               hours_to_empty=None, daily_budget_pct=None)
    return dict(**public, stale=stale, windows=windows, available_cards=len(active), official_cards=official,
                reminders={k: getattr(cfg, k) for k in alerts.OPTIONS},
                wechat=any(u.startswith("schan://") for u in cfg.apprise_urls),
                cards=cards, events=events, sources=list(cfg.rss_sources),
                tibo_reset=upcoming, has_recent_reset_notice=notice, refreshing=usage_lock.locked() or radar_lock.locked(),
                advice=windows[0]["advice"] if windows else None)


@app.get("/api/advice")
def recommendation():
    return state()["advice"]


@app.post("/api/wechat")
def wechat(body: dict):
    options = body.get("reminders", {})
    if not isinstance(options, dict) or any(k not in alerts.OPTIONS or type(v) is not bool
                                            for k, v in options.items()):
        raise HTTPException(422, "提醒设置无效")
    key = body.get("sendkey", "")
    if not isinstance(key, str) or (key and not re.fullmatch(r"SCT[A-Za-z0-9_-]{10,200}", key)):
        raise HTTPException(422, "请输入 Server 酱 Turbo 的 SCT 开头密钥")
    urls = [u for u in cfg.apprise_urls if not u.startswith("schan://")]
    if key:
        url = "schan://" + key
        if not x_radar.apprise.Apprise().add(url):
            raise HTTPException(422, "密钥格式无效")
        urls.append(url)
    elif "sendkey" not in body:
        urls = list(cfg.apprise_urls)
    if not any(u.startswith("schan://") for u in urls):
        options = dict.fromkeys(alerts.OPTIONS, False)
    path = DATA / "config.yaml"
    try:
        config = (yaml.safe_load(path.read_text("utf-8")) or {}) if path.exists() else {}
        config["apprise_urls"] = urls
        config.update(options)
        output = NamedTemporaryFile(dir=DATA, prefix="config.", suffix=".tmp", delete=False,
                                    mode="w", encoding="utf-8")
        pending = Path(output.name)
        try:
            with output:
                yaml.safe_dump(config, output, allow_unicode=True, sort_keys=False)
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)
    except (OSError, yaml.YAMLError, TypeError):
        raise HTTPException(500, "请检查本地配置文件") from None
    cfg.apprise_urls = urls
    for name, value in options.items():
        setattr(cfg, name, value)
    with database.connect() as db:
        for dest, in db.execute("SELECT DISTINCT destination FROM notifications").fetchall():
            if not any(alerts.target(u) == dest for u in urls):
                db.execute("DELETE FROM notifications WHERE destination=?", (dest,))
        for name, enabled in options.items():
            if not enabled:
                db.execute("DELETE FROM notifications WHERE kind=? AND done!=1", (name,))
    return state()


@app.post("/api/refresh")
def refresh():
    refresh_usage()
    refresh_radar()
    return state()


class Calibration(BaseModel):
    remaining_pct: float = Field(ge=0, le=100)
    reset_at: int = Field(le=253402300799)


@app.post("/api/calibrate")
def calibrate(data: Calibration):
    now = int(time.time())
    if data.reset_at <= now:
        raise HTTPException(422, "重置时间需晚于当前时间")
    database.save([("manual", "手动校准", data.remaining_pct, data.reset_at, None)], now, account())
    return state()


@app.post("/api/resume")
def resume():
    with database.connect() as db:
        db.execute("DELETE FROM snapshots WHERE scope='manual' AND owner=?", (account(),))
    return state()


class Card(BaseModel):
    source: str = Field(min_length=1, max_length=100)
    expires_at: int | None = Field(None, le=253402300799)
    quantity: int = Field(1, ge=1, le=100)


@app.post("/api/cards")
def add(data: Card):
    now = int(time.time())
    if not data.source.strip() or (data.expires_at is not None and data.expires_at <= now):
        raise HTTPException(422, "请填写来源并检查有效期")
    with database.connect() as db:
        db.executemany("INSERT INTO cards(source,created_at,expires_at,owner) VALUES(?,?,?,?)",
                       [(data.source.strip(), now, data.expires_at, account())] * data.quantity)
    return state()


@app.post("/api/cards/{card_id}/{action}")
def record(card_id: int, action: str):
    now = int(time.time())
    column = {"use": "used_at", "remove": "removed_at"}.get(action)
    if not column or not 0 < card_id < 2**63:
        raise HTTPException(404, "操作无效")
    with database.connect() as db:
        updated = db.execute(f"""UPDATE cards SET {column}=? WHERE id=? AND used_at IS NULL
          AND removed_at IS NULL AND (expires_at IS NULL OR expires_at>?) AND owner=?""", (now, card_id, now, account()))
        if not updated.rowcount:
            raise HTTPException(409, "该卡不存在或已失效")
    return state()


if __name__ == "__main__":
    import uvicorn
    from launch import port
    uvicorn.run(app, host="127.0.0.1", port=port, access_log=False)
