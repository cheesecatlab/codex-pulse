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
           has_recent_reset_notice=False):
    rate = burn_rate_per_hour
    left = None if rate is None else remaining_pct - rate * hours_to_reset
    eta = remaining_pct / rate if rate else None
    daily = remaining_pct * 24 / hours_to_reset if hours_to_reset > 24 else None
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
        reason += " 近期有重置预告，实际刷新前仍按原额度计划。"
    return dict(title=title, reason=reason, action=action, hours_to_empty=eta,
                daily_budget_pct=daily)
