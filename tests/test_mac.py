from mac_app import radar_text, summary


def sample(**changes):
    window = dict(scope="weekly", remaining_pct=75, reset_at=432100, label="7 天额度",
                  advice=dict(title="按预算使用", daily_budget_pct=15))
    window.update(changes)
    return dict(windows=[window], available_cards=3, official_cards=0,
                plan="pro", usage_errors=[])


def test_mac_budget_and_cards():
    title, amount, plan, hint = summary(sample(), 100)
    assert title == "Codex 75%" and "5天 00:00" in amount
    assert "官方卡 0 张" in plan and "15.0%" in hint
    assert "费用估算" in summary(sample(scope="budget"), 100)[2]


def test_mac_stale_and_manual():
    data = sample()
    data["usage_errors"] = ["订阅暂不可用"]
    assert summary(data, 100)[0] == "缓存 75%"
    data["windows"][0]["scope"] = "manual"
    assert summary(data, 100)[0] == "手动 75%"
    assert summary(data, 432100)[1] == "等待刷新"
    assert summary({}, 100)[1] == "暂无额度"


def test_mac_radar():
    assert "暂无" in radar_text({"radar_state": "online"})
    assert "离线" in radar_text({"radar_state": "offline"})
    assert "缓存" in radar_text({"radar_state": "partial", "tibo_reset": {"at": None}})
