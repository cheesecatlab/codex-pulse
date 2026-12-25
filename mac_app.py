"""Native macOS menu bar and panel sharing the local Codex Pulse service."""
import os
import sys
import time
import webbrowser

import launch
from core.advisor import compact_pct


def window_line(w, now):
    mins = max(0, (int(w["reset_at"] - now) + 59) // 60)
    days, mins = divmod(mins, 1440)
    timer = (f"{days}天 " if days else "") + f"{mins//60:02}:{mins%60:02}"
    return f"{w['label']}  {w['remaining_pct']:g}%   ·   {timer} 后重置"


def summary(state, now):
    """Use the dashboard's priority ordering and never present stale data as live."""
    if not state.get("windows"):
        return "Pulse —", "暂无额度", "请打开看板检查登录或手动校准", ""
    w = state["windows"][0]
    pct = f"{w['remaining_pct']:g}%"
    if w["reset_at"] <= now:
        return "Pulse —", "等待刷新", "请稍后查看最新读数", ""
    stale = w["scope"] != "manual" and state.get("stale", False)
    label = "缓存" if stale else "手动" if w["scope"] == "manual" else "Codex"
    cards = state["official_cards"]
    info = f"官方卡 {cards} 张" if cards is not None else f"台账 {state['available_cards']} 张"
    if w["scope"] == "budget":
        info = "费用估算"
    advice = w["advice"]
    daily = advice["daily_budget_pct"]
    hint = f"24 小时建议用量 {daily:.1f}%" if advice["title"] == "按预算使用" else advice["title"]
    title = f"{label} {pct}"
    if len(state["windows"]) > 1:
        title = ("缓存 " if stale else "") + " · ".join(
            x["label"].replace("额度", "").replace(" ", "") + " " + compact_pct(x["remaining_pct"])
            for x in state["windows"][:2])
        info += "  ·  关注" + w["label"].replace("额度", "")
    return (title, window_line(w, now),
            f"{(state.get('plan') or '').upper()}  ·  {info}".strip(" ·"),
            "缓存读数，请检查登录或网络" if stale else hint)


def radar_text(state):
    item = state.get("tibo_reset")
    online = state.get("radar_state") == "online"
    if item:
        when = time.strftime("%m/%d %H:%M", time.localtime(item["at"])) if item["at"] else ""
        return ("预告" if online else "缓存") + (f" · {when}{item['suffix']} 重置" if when else " · 时间待定")
    return {"online": "暂无重置预告", "disabled": "监控已关闭", "partial": "部分来源可用",
            "offline": "暂时离线，自动重试中"}.get(state.get("radar_state"), "正在同步")


def run():
    import AppKit as ui
    import objc
    from Foundation import NSObject, NSTimer, NSUserDefaults, NSMakeRect

    app = ui.NSApplication.sharedApplication()
    app.setActivationPolicy_(ui.NSApplicationActivationPolicyAccessory)
    defaults = NSUserDefaults.standardUserDefaults()
    try:
        launch.ensure_service(embedded=True)
        from main import state
    except (Exception, SystemExit):
        alert = ui.NSAlert.alloc().init()
        alert.setMessageText_("Codex Pulse 无法启动")
        alert.setInformativeText_(f"请检查 config.yaml，并确认本机端口 {launch.port} 未被占用。")
        alert.runModal()
        return 1

    class PulseController(NSObject):
        @objc.python_method
        def setup(self):
            self.item = ui.NSStatusBar.systemStatusBar().statusItemWithLength_(ui.NSVariableStatusItemLength)
            self.menu = ui.NSMenu.alloc().init()
            for title, action, key in [
                ("显示 / 隐藏浮窗", "toggle:", "m"), ("打开用量看板", "dashboard:", "o"),
                ("浮窗置顶", "pin:", "p"), ("选择背景图片…", "choose:", "b"),
                ("恢复默认背景", "reset:", ""), ("退出 Codex Pulse", "quit:", "q")
            ]:
                entry = self.menu.addItemWithTitle_action_keyEquivalent_(title, action, key)
                entry.setTarget_(self)
            self.item.setMenu_(self.menu)
            self.panel = ui.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
                NSMakeRect(0, 0, 352, 222), ui.NSWindowStyleMaskTitled | ui.NSWindowStyleMaskClosable |
                ui.NSWindowStyleMaskNonactivatingPanel, ui.NSBackingStoreBuffered, False)
            panel = self.panel
            panel.setTitle_("Codex Pulse")
            panel.setReleasedWhenClosed_(False)
            panel.setHidesOnDeactivate_(False)
            panel.setMovableByWindowBackground_(True)
            panel.setBackgroundColor_(ui.NSColor.colorWithCalibratedRed_green_blue_alpha_(.065,.23,.20,1))
            panel.center()
            panel.setFrameAutosaveName_("CodexPulseWidget")
            self.set_level()
            view = panel.contentView()
            self.photo = ui.NSImageView.alloc().initWithFrame_(view.bounds())
            self.photo.setImageScaling_(ui.NSImageScaleProportionallyUpOrDown)
            view.addSubview_(self.photo)
            view.setWantsLayer_(True)
            view.layer().setMasksToBounds_(True)
            self.labels = []
            for y, size in [(183,16),(153,15),(122,14),(90,16),(56,13)]:
                field = ui.NSTextField.labelWithString_("")
                field.setFrame_(NSMakeRect(16,y,320,35))
                field.setFont_(ui.NSFont.boldSystemFontOfSize_(size))
                field.setTextColor_(ui.NSColor.whiteColor())
                view.addSubview_(field)
                self.labels.append(field)
            path = defaults.stringForKey_("PulseBackground")
            self.show_background(ui.NSImage.alloc().initWithContentsOfFile_(path) if path else None)
            button = ui.NSButton.buttonWithTitle_target_action_("打开看板 ↗", self, "dashboard:")
            button.setFrame_(NSMakeRect(12,14,128,34))
            view.addSubview_(button)
            self.loginButton = ui.NSButton.buttonWithTitle_target_action_("登录 Codex ↗", self, "signIn:")
            self.loginButton.setFrame_(NSMakeRect(155,14,178,34))
            view.addSubview_(self.loginButton)
            if not defaults.boolForKey_("PulseHidden"):
                panel.orderFrontRegardless()
            self.tick_(None)
            self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
                3, self, "tick:", None, True)

        def tick_(self, sender):
            try:
                data = state()
                self.loginInfo = data.get("login")
                self.loginButton.setHidden_(not self.loginInfo)
                if self.loginInfo:
                    self.loginButton.setEnabled_(not self.loginInfo["busy"] and self.loginInfo["supported"])
                    self.loginButton.setTitle_("等待中…" if self.loginInfo["busy"] else "登录 Codex ↗")
                now = int(time.time())
                title, amount, plan, hint = summary(data, now)
                windows = data["windows"]
                extra = window_line(windows[1], now) if len(windows) > 1 else data.get("missing_window", "")
                if self.loginInfo and not windows:
                    amount, plan = "连接你的 Codex", self.loginInfo["message"]
                radar = "Tibo  ·  " + radar_text(data)
            except Exception:
                extra = ""
                title, amount, plan, hint, radar = "Pulse —", "同步失败", "请打开看板检查", "", ""
            self.item.button().setTitle_(title)
            for label, text in zip(self.labels, (amount, extra, plan, hint, radar)):
                label.setStringValue_(text)
                label.setToolTip_(text)

        @objc.python_method
        def set_level(self):
            pinned = not defaults.boolForKey_("PulseUnpinned")
            self.panel.setLevel_(ui.NSFloatingWindowLevel if pinned else ui.NSNormalWindowLevel)
            self.menu.itemAtIndex_(2).setState_(int(pinned))

        def pin_(self, sender):
            defaults.setBool_forKey_(not defaults.boolForKey_("PulseUnpinned"), "PulseUnpinned")
            self.set_level()

        def toggle_(self, sender):
            hidden = self.panel.isVisible()
            if hidden:
                self.panel.orderOut_(None)
            else:
                self.panel.orderFrontRegardless()
            defaults.setBool_forKey_(hidden, "PulseHidden")

        def signIn_(self, sender):
            from main import start_login, LoginRequest, HTTPException
            if not self.loginInfo:
                return
            download = self.loginInfo["download"]
            if download:
                alert = ui.NSAlert.alloc().init()
                alert.setMessageText_("下载官方 Codex 组件并登录？")
                alert.setInformativeText_("将从 OpenAI 官方 GitHub 下载约 140 MB，校验后打开浏览器。")
                alert.addButtonWithTitle_("继续")
                alert.addButtonWithTitle_("取消")
                if alert.runModal() != ui.NSAlertFirstButtonReturn:
                    return
            try:
                start_login(LoginRequest(download=download))
            except HTTPException:
                ui.NSBeep()
            self.tick_(None)

        def dashboard_(self, sender):
            webbrowser.open(launch.url)

        @objc.python_method
        def show_background(self, image):
            from core.config import ROOT
            custom = bool(image and image.isValid())
            bounds = self.panel.contentView().bounds()
            if not custom:
                image = ui.NSImage.alloc().initWithContentsOfFile_(str(ROOT / "web/default.jpg"))
                if image:
                    width = bounds.size.width
                    height = width * image.size().height / image.size().width
                    bounds = NSMakeRect(0, (bounds.size.height - height) * .46, width, height)
            self.photo.setFrame_(bounds)
            self.photo.setImage_(image)
            for field in self.labels:
                field.setTextColor_(ui.NSColor.whiteColor() if custom or not image else ui.NSColor.blackColor())
                shadow = ui.NSShadow.alloc().init()
                shadow.setShadowColor_(ui.NSColor.blackColor())
                shadow.setShadowBlurRadius_(4)
                field.setShadow_(shadow if custom else None)

        def choose_(self, sender):
            picker = ui.NSOpenPanel.openPanel()
            picker.setAllowedFileTypes_(["png", "jpg", "jpeg", "heic"])
            if picker.runModal() == ui.NSModalResponseOK:
                path = picker.URL().path()
                image = ui.NSImage.alloc().initWithContentsOfFile_(path)
                if image and image.isValid():
                    self.show_background(image)
                    defaults.setObject_forKey_(path, "PulseBackground")
                else:
                    ui.NSBeep()

        def reset_(self, sender):
            self.show_background(None)
            defaults.removeObjectForKey_("PulseBackground")

        def quit_(self, sender):
            self.timer.invalidate()
            app.stop_(None)

    controller = PulseController.alloc().init()
    try:
        controller.setup()
        if "--smoke-test" in sys.argv:
            from main import cfg
            if not cfg.offline or not launch.ready() or os.environ.get("PULSE_TEST_HOME") != os.environ.get("HOME"):
                raise RuntimeError("Smoke test requires an isolated offline dashboard")
            from urllib.request import Request
            import json
            body = json.dumps(dict(remaining_pct=75, reset_at=int(time.time()) + 432000)).encode()
            request = Request(launch.url + "api/calibrate", body,
                              {"Content-Type": "application/json", "X-Pulse": "1"})
            with launch.opener.open(request, timeout=5) as response:
                assert json.load(response)["windows"][0]["remaining_pct"] == 75
            controller.tick_(None)
            assert controller.item.button().title() == "手动 75%"
            assert "75%" in controller.labels[0].stringValue()
            controller.toggle_(None)
            controller.toggle_(None)
            assert launch.ready()
        else:
            app.run()
    finally:
        launch.server.should_exit = True
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(run())
