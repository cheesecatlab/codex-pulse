def compact_pct(value):
    """Keep small positive balances distinct from an exhausted window."""
    if 0 < value < 1:
        return "<1%"
    if 99 < value < 100:
        return ">99%"
    return f"{value:.0f}%"


def plan_info(plan, windows):
    """Plan names describe typical allowances, never invent a balance or deadline."""
    plan = (plan or "").lower().replace("-", "_").replace(" ", "_")
    labels = {w["label"] for w in windows}
    if windows and windows[0]["scope"] == "manual":
        return "手动校准仅展示模拟窗口，恢复自动同步后可查看套餐额度。", ""
    if windows and windows[0]["scope"] == "budget":
        return "API 月预算按本地费用估算，不代表订阅余额，不能用重置卡补充。", ""
    if plan in ("plus", "business_standard"):
        note = "同一次使用可能同时消耗 5 小时和周额度。两者分别重置，任一耗尽都可能受限。"
        for name in ("5 小时额度", "7 天额度"):
            if name not in labels and len(windows) == 1 and "订阅额度" not in labels:
                return note, name + "未返回，请核对官方用量页"
        return note, ""
    if plan == "pro" or plan.startswith("pro_") or plan == "business_premium":
        return "共享额度通常按周重置。其他共享用量也会影响余额，以账号实际窗口为准。", ""
    if plan == "go":
        return "Go 通常按月分配额度，按账号返回的刷新日期规划。", ""
    if plan in ("business", "team", "enterprise", "edu", "education"):
        return "工作区席位和计费方式可能不同。共享点数、组织预算及额外限制请向管理员确认。", ""
    if plan == "free":
        return "免费账号按实际返回的窗口监控，活动额度与重置机会以官方通知为准。", ""
    return "按账号实际返回的额度窗口计算，不预设套餐上限。", ""


def prioritize(windows, missing):
    """Pick the first constraint without adding percentages across windows."""
    def risk(w):
        a = w["advice"]
        if a["title"] in ("省流降级模式", "最佳用卡时机"):
            return 0, a["hours_to_empty"] or 0
        if a["title"] == "注意消耗":
            return 1, -1
        if a["title"] == "放开用":
            return 2, w["remaining_pct"]
        return 1, 0 if a["daily_budget_pct"] is not None else 1
    windows.sort(key=risk)
    if not windows:
        return
    w = windows[0]
    rec = w["advice"]
    if missing and rec["title"] == "放开用":
        rec.update(title="核对额度", reason=missing + "。", action="确认另一窗口的余量后再安排大任务。")
    if len(windows) > 1 and rec["title"] == "放开用":
        rec.update(title="节奏健康", reason="多个窗口分别刷新，短期余量不能结转。",
                   action="按当前节奏使用，开始长任务前同时核对两个窗口。")
    if rec["title"] == "最佳用卡时机" and w["label"] == "5 小时额度" and w["hours_to_reset"] <= 1:
        if not any(risk(x)[0] == 0 for x in windows[1:]):
            rec.update(title="优先等刷新", reason="5 小时窗口将在一小时内恢复。",
                       action="能暂停就等自然刷新，保留重置卡。周额度需单独核对。")


def burn_rate(rows):
    """样本按时间倒序，遇到补充额度或新周期立即截断。"""
    if not rows:
        return None
    first = last = rows[0]
    for row in rows[1:]:
        if row["reset_at"] != first["reset_at"] or row["remaining_pct"] < last["remaining_pct"]:
            break
        last = row
    seconds = first["ts"] - last["ts"]
    if seconds < 60:
        return None
    return (last["remaining_pct"] - first["remaining_pct"]) * 3600 / seconds


def advise(remaining_pct, hours_to_reset, burn_rate_per_hour, available_cards,
           has_recent_reset_notice=False, *, early_hours=None, applies=False):
    rate = burn_rate_per_hour
    left = None if rate is None else remaining_pct - rate * hours_to_reset
    eta = 0 if remaining_pct == 0 else remaining_pct / rate if rate else None
    daily = remaining_pct * 24 / hours_to_reset if hours_to_reset > 24 else None
    if (has_recent_reset_notice and rate is not None and early_hours is not None
            and 0 < early_hours < hours_to_reset and remaining_pct > 0):
        projected = remaining_pct - rate * early_hours
        if projected > 0 and applies:
            title = "放开用" if projected > 20 else "正常使用" if projected >= 5 else "注意消耗"
            reason = f"预告覆盖当前套餐，按目前速度，到预告时间预计剩余 {projected:.1f}%。"
            action = "优先保留关键任务的额度。" if projected < 5 else "可按当前节奏使用，实际重置以账号读数为准。"
            return dict(title=title, reason=reason, action=action, hours_to_empty=eta, daily_budget_pct=None)
        if (not applies and early_hours <= 24 and projected > 20 and eta and eta > 24
                and left is not None and left < 0):
            return dict(title="额度充足，可正常使用",
                        reason=f"按当前速度，到预告时间预计剩余 {projected:.1f}%。本次预告未明确覆盖你的套餐。",
                        action=f"先按平时节奏使用，暂不加量。若未提前重置，预计 {eta:.1f} 小时后耗尽。",
                        hours_to_empty=eta, daily_budget_pct=daily)
    if remaining_pct == 0 or (left is not None and left < 0):
        reason = "额度已经耗尽。" if not remaining_pct else f"预计 {eta:.1f} 小时后耗尽，早于自然刷新。"
        if available_cards:
            title = "最佳用卡时机"
            action = f"有 {available_cards} 张卡可用，建议额度耗尽时再激活 1 张，优先用临期卡。"
        else:
            title = "省流降级模式"
            action = "简单任务切到轻量或免费模型，把余额留给复杂任务。"
    elif daily is not None:
        title = "按预算使用"
        reserve = f"有 {available_cards} 张备用卡" if available_cards else "没有可用重置卡"
        reason = f"距刷新还有 {hours_to_reset / 24:.1f} 天，{reserve}。"
        action = f"未来 24 小时建议用量约 {daily:.1f} 个百分点，届时尽量保留 {remaining_pct - daily:.1f}% 额度。"
    elif left is not None and left > 20:
        title = "放开用"
        reason = f"刷新已在 24 小时内，按当前速度预计还剩 {left:.1f}%。"
        action = "可提前处理需要较多额度的任务，留意其他窗口。"
    elif rate is None:
        title, reason, action = "节奏健康", "正在积累样本，暂时无法预测。", "保持当前节奏，稍后查看消耗速率。"
    else:
        title, reason, action = "节奏健康", "消耗速度与刷新周期匹配。", "维持当前节奏即可。"
    if has_recent_reset_notice:
        if applies and early_hours and eta is not None and eta <= early_hours < hours_to_reset:
            reason = f"预计 {eta:.1f} 小时后耗尽，可能撑不到预告的提前重置。"
        else:
            reason += " 预告尚不适用于本次估算，按自然刷新计划。"
    return dict(title=title, reason=reason, action=action, hours_to_empty=eta,
                daily_budget_pct=daily)
