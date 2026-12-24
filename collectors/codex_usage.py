"""只读取本地凭证，固定目标域名，禁止重定向和写回凭证。"""
import json
import hashlib
import math
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import httpx


def normalize(data, now):
    cards = (data.get("rate_limit_reset_credits") or {}).get("available_count")
    cards = cards if type(cards) is int and cards >= 0 else None
    result = []
    for name, w in (data.get("rate_limit") or {}).items():
        if not isinstance(w, dict) or "used_percent" not in w:
            continue
        used = float(w["used_percent"])
        reset = int(w.get("reset_at") or now + int(w.get("reset_after_seconds", 0)))
        if not math.isfinite(used) or not now < reset < 253402300800:
            continue
        seconds = int(w.get("limit_window_seconds") or 0)
        label = "订阅额度"
        for unit, suffix in [(86400, "天"), (3600, "小时"), (60, "分钟")]:
            if seconds and seconds % unit == 0:
                label = f"{seconds // unit} {suffix}额度"
                break
        result.append((name, label, max(0, min(100, 100 - used)), reset, cards))
    return result


def credentials():
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")
    try:
        tokens = json.loads((home / "auth.json").read_text("utf-8-sig")).get("tokens")
        if isinstance(tokens, dict) and isinstance(tokens.get("access_token"), str):
            return tokens
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def owner(tokens):
    key = tokens.get("account_id") or tokens.get("access_token")
    return hashlib.sha256(str(key).encode()).hexdigest() if key else "local"


def subscription(now, tokens):
    if not tokens.get("access_token"):
        return [], None
    headers = {"Authorization": "Bearer " + tokens["access_token"]}
    if tokens.get("account_id"):
        headers["ChatGPT-Account-Id"] = tokens["account_id"]
    response = httpx.get("https://chatgpt.com/backend-api/wham/usage",
                         headers=headers, timeout=10, follow_redirects=False)
    data = response.raise_for_status().json()
    plan = data.get("plan_type")
    return normalize(data, now), plan[:40] if isinstance(plan, str) else None


def monthly(data, now):
    rows = data["daily"] if isinstance(data, dict) else data
    month = datetime.fromtimestamp(now).strftime("%Y-%m")
    tokens = cost = 0
    for row in rows:
        if str(row["date"])[:7] != month:
            continue
        tokens += int(row["totalTokens"])
        cost += float(row.get("costUSD", row.get("totalCost", row.get("cost"))))
    if not math.isfinite(cost) or cost < 0:
        raise ValueError
    return {"tokens": tokens, "cost_usd": round(cost, 6), "month": month}


def collect(cfg, now, tokens):
    windows, warnings, details, plan = [], [], None, None
    if cfg.offline:
        return [], None, ["离线模式"], None
    try:
        windows, plan = subscription(now, tokens)
    except (OSError, ValueError, TypeError, AttributeError, OverflowError, httpx.HTTPError):
        pass
    if not windows and not cfg.monthly_budget_usd:
        warnings.append("订阅暂不可用，可手动校准")
    if cfg.ccusage or cfg.monthly_budget_usd:
        try:
            npx = shutil.which("npx.cmd" if os.name == "nt" else "npx")
            if not npx:
                raise FileNotFoundError
            output = subprocess.run([npx, "--yes", "ccusage@latest", "codex", "--json"],
                                    capture_output=True, timeout=60, check=True,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            details = monthly(json.loads(output.stdout), now)
            if cfg.monthly_budget_usd and not windows:
                dt = datetime.fromtimestamp(now)
                end = datetime(dt.year + (dt.month == 12), dt.month % 12 + 1, 1)
                pct = max(0, 100 * (1 - details["cost_usd"] / cfg.monthly_budget_usd))
                windows.append(("budget", "月度预算", pct, int(end.timestamp()), None))
        except (OSError, ValueError, TypeError, KeyError, AttributeError,
                subprocess.SubprocessError, OverflowError):
            warnings.append("ccusage 不可用，请检查 Node 和日志")
    return windows, details, warnings, plan
