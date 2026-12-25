import re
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
from core import advisor, database
from core.config import DATA, ROOT, load

cfg = load()
usage_lock, radar_lock = Lock(), Lock()
status = {"usage_errors": ["正在采集"], "notification_errors": [], "details": None}


def account():
    return codex_usage.owner({} if cfg.offline else codex_usage.credentials())


def refresh_usage():
    if not usage_lock.acquire(False):
        return
    try:
        now = int(time.time())
        tokens = {} if cfg.offline else codex_usage.credentials()
        owner = codex_usage.owner(tokens)
        windows, details, errors, plan = codex_usage.collect(cfg, now, tokens)
        if windows:
            database.save(windows, now, owner)
        status.update(usage_errors=errors, details=details, plan=plan, owner=owner)
    finally:
        usage_lock.release()


def refresh_radar(force=True):
    if not radar_lock.acquire(False):
        return
    try:
        issues = x_radar.poll(cfg, force)
        if issues or force:
            status["notification_errors"] = issues
    finally:
        radar_lock.release()


def sync_login():
    if not cfg.offline and status.get("owner") != account():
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


@app.get("/api/status")
def state():
    now = int(time.time())
    owner = account()
    public = status.copy()
    public.update(x_radar.health(cfg, now))
    if public.pop("owner", None) != owner:
        public.update(plan=None, details=None, usage_errors=["正在同步当前账号，可点击立即刷新"])
    with database.connect() as db:
        cards = [dict(r) for r in db.execute("SELECT id,source,created_at,expires_at,used_at,removed_at FROM cards WHERE owner=? ORDER BY id DESC", (owner,))]
        active = [c for c in cards if not c["used_at"] and not c["removed_at"]
                  and (c["expires_at"] or now+1) > now]
        events = [dict(r) for r in db.execute("SELECT * FROM x_events ORDER BY published DESC LIMIT 30")]
        for event in events:
            event["gift_label"] = x_radar.gift_label(event["title"])
        upcoming = x_radar.next_reset(events, now) if public["radar_state"] != "disabled" else None
        notice = bool(upcoming) and public["radar_state"] in ("online", "partial")
        # 校准覆盖自动窗口，超时后自动恢复。自动读数仍在后台更新。
        manual = db.execute("""SELECT * FROM snapshots WHERE scope='manual' AND owner=?
                            ORDER BY id DESC LIMIT 1""", (owner,)).fetchone()
        auto = db.execute("""SELECT * FROM snapshots WHERE scope!='manual' AND owner=?
            AND ts=(SELECT max(ts) FROM snapshots WHERE scope!='manual' AND owner=?)
            AND reset_at>? ORDER BY id DESC""", (owner, owner, now)).fetchall()
        official = auto[0]["official_cards"] if auto else None
        rows = [manual] if manual and manual["reset_at"] > now else auto
        windows = []
        for row in rows:
            w = dict(row)
            w.pop("owner")
            history = db.execute("""SELECT * FROM snapshots WHERE scope=? AND ts>=? AND owner=?
                                  ORDER BY id DESC""", (w["scope"], now - 86400, owner)).fetchall()
            rate = advisor.burn_rate(history)
            hours = (w["reset_at"] - now) / 3600
            pct = w["remaining_pct"]
            eta = pct / rate if rate else 0 if pct == 0 else None
            usable = sum(not c["expires_at"] or c["expires_at"] > now + (eta or 0) * 3600
                         for c in active)
            count = usable if official is None else official
            budget = w["scope"] == "budget"
            rec = advisor.advise(pct, hours, rate, 0 if budget else count, notice and not budget and pct > 0)
            w.update(burn_rate_per_hour=rate, hours_to_reset=hours, advice=rec)
            windows.append(w)
    # 任一窗口可能卡住任务，优先显示最早耗尽的风险。
    priority = {"省流降级模式": 0, "最佳用卡时机": 0, "按预算使用": 1, "节奏健康": 2, "放开用": 3}
    windows.sort(key=lambda w: (priority[w["advice"]["title"]],
                                w["advice"]["hours_to_empty"] if w["advice"]["hours_to_empty"] is not None else float("inf")))
    return dict(**public, windows=windows, available_cards=len(active), official_cards=official,
                wechat=any(u.startswith("schan://") for u in cfg.apprise_urls),
                cards=cards, events=events, sources=list(cfg.rss_sources),
                tibo_reset=upcoming, has_recent_reset_notice=notice, refreshing=usage_lock.locked() or radar_lock.locked(),
                advice=windows[0]["advice"] if windows else None)


@app.get("/api/advice")
def recommendation():
    return state()["advice"]


@app.post("/api/wechat")
def wechat(body: dict):
    key = body.get("sendkey")
    if not isinstance(key, str) or (key and not re.fullmatch(r"SCT[A-Za-z0-9_-]{10,200}", key)):
        raise HTTPException(422, "请输入 Server 酱 Turbo 的 SCT 开头密钥")
    urls = [u for u in cfg.apprise_urls if not u.startswith("schan://")]
    if key:
        url = "schan://" + key
        if not x_radar.apprise.Apprise().add(url):
            raise HTTPException(422, "密钥格式无效")
        urls.append(url)
    path = DATA / "config.yaml"
    try:
        config = (yaml.safe_load(path.read_text("utf-8")) or {}) if path.exists() else {}
        config["apprise_urls"] = urls
        path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), "utf-8")
    except (OSError, yaml.YAMLError, TypeError):
        raise HTTPException(500, "请检查本地配置文件") from None
    cfg.apprise_urls = urls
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
