import pytest

from core.advisor import advise, burn_rate


@pytest.mark.parametrize("pct,hours,rate,cards,notice,title", [
    (90, 5, 2, 0, False, "放开用"),
    (10, 5, 4, 1, True, "最佳用卡时机"),
    (10, 5, 4, 0, True, "省流降级模式"),
    (10, 5, 4, 1, False, "最佳用卡时机"),
    (10, 5, 4, 0, False, "省流降级模式"),
    (30, 5, 2, 4, False, "节奏健康"),
    (10, 5, 2, 0, False, "节奏健康"),
    (0, 5, None, 0, False, "省流降级模式"),
])
def test_advisor(pct, hours, rate, cards, notice, title):
    a = advise(pct, hours, rate, cards, notice)
    assert a["title"] == title and a["reason"] and a["action"]
    if rate:
        assert a["hours_to_empty"] == pct/rate


def test_weekly_budget_without_cards():
    rec = advise(91, 145.72, .16, 0)
    assert rec["title"] == "按预算使用"
    assert round(rec["daily_budget_pct"], 1) == 15.0
    assert "76.0%" in rec["action"]


def test_rate_ignores_previous_cycle():
    rows = [dict(ts=t, remaining_pct=p, reset_at=r) for t,p,r in
            [(7200, 80, 9000), (3600, 92, 9000), (0, 5, 8000)]]
    assert burn_rate(rows) == 12
    assert burn_rate(rows[:1]) is None
    rows[1]["remaining_pct"] = 70
    assert burn_rate(rows) is None
