"""Windows 额度浮窗。只从本机看板读取状态。"""
from collections import deque
import ctypes
import json
import site
import sys
import time
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tkinter import filedialog, messagebox

# 直接运行图形版解释器时，仍从项目虚拟环境加载依赖。
if not getattr(sys, "frozen", False) and sys.prefix == sys.base_prefix:
    packages = Path(__file__).resolve().parent / ".venv" / "Lib" / "site-packages"
    if packages.is_dir():
        site.addsitedir(str(packages))

import win32com.client
import pywintypes

import win32api
import win32gui
import win32con as wc
import win32event

import launch
from core.advisor import compact_pct
from core.config import DATA, ROOT

DEFAULT_BG = ROOT / "web/default.jpg"

TITLE = "Codex Pulse · 桌面浮窗"
if launch.port != 8765:
    TITLE += f" ({launch.port})"
TRAY_CLASS = f"CodexPulseTray{launch.port}"
TRAY_EVENT = wc.WM_APP + 1
SHOW_WIDGET = wc.WM_APP + 2
TASKBAR_CREATED = win32gui.RegisterWindowMessage("TaskbarCreated")
PREFS = DATA / "widget.json"
BG, FG, ACCENT, MUTED = "#202c39", "#f8fafc", "#a9cce8", "#dee8f1"
TOOLBAR, PRIMARY, INK = "#e5eaf0", "#2e506e", "#172330"


def read_status():
    if not launch.ready():
        launch.ensure_service()
    with launch.opener.open(launch.url + "api/status", timeout=4) as response:
        return json.load(response)


def countdown(seconds):
    if seconds <= 0:
        return "等待刷新"
    minutes = (int(seconds) + 59) // 60
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    return (f"{days}天 " if days else "") + f"{hours:02}:{minutes:02}"


def background(path, width, height):
    """用 Windows 内置 WIA 居中裁剪图片，不改动原文件。"""
    src = Path(path)
    if src.drive.startswith("\\\\") or not src.is_absolute() or src.stat().st_size > 32*1024*1024:
        raise ValueError
    image = win32com.client.Dispatch("WIA.ImageFile")
    image.LoadFile(str(src))
    w, h = image.Width, image.Height
    if not w or not h or w*h > 50000000:
        raise ValueError
    dx = max(0, (w - max(1, h * width // height)) // 2)
    dy = max(0, (h - max(1, w * height // width)) // 2)
    # Keep the bear visible in the landscape viewport without stretching the artwork.
    top = int(dy * 1.08) if src == DEFAULT_BG and height > width / 2 else dy
    editor = win32com.client.Dispatch("WIA.ImageProcess")
    for name, options in [
        ("Crop", dict(Left=dx, Right=dx, Top=top, Bottom=2*dy-top)),
        ("Scale", dict(MaximumWidth=width, MaximumHeight=height, PreserveAspectRatio=False)),
        ("Convert", dict(FormatID="{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}")),
    ]:
        editor.Filters.Add(editor.FilterInfos(name).FilterID)
        for key, value in options.items():
            editor.Filters(editor.Filters.Count).Properties(key).Value = value
    return tk.PhotoImage(data=bytes(editor.Apply(image).FileData.BinaryData))


class Widget:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title(TITLE)
        root.overrideredirect(True)
        root.configure(bg=BG)
        root.resizable(False, False)
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.scale = max(1, root.winfo_fpixels("1i") / 96)
        self.work = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))["Work"]
        self.width = self.px(314)
        self.x, self.y = self.work[2] - self.width - self.px(22), self.work[1] + self.px(72)
        self.pinned, self.compact = True, False
        self.path = ""
        self.photo = None
        try:
            x, y, pinned, compact, *extra = json.loads(PREFS.read_text("utf-8"))
            self.x, self.y = int(x), int(y)
            self.pinned, self.compact = bool(pinned), bool(compact)
            if extra and isinstance(extra[0], str):
                self.path = extra[0]
        except (OSError, ValueError, TypeError, OverflowError):
            pass

        self.canvas = tk.Canvas(root, bg=BG, highlightthickness=0, cursor="fleur")
        self.canvas.pack(fill="both", expand=True)
        self.quit_btn = self.button(root, "×", self.hide, 16)
        self.fold_btn = self.button(root, "收起", self.toggle)
        self.pin_btn = self.button(root, "", self.pin)
        self.open_btn = self.button(root, "看板 ↗", self.open)
        self.open_btn.configure(bg=PRIMARY, fg=FG, highlightbackground=PRIMARY, highlightcolor=INK)
        self.login_btn = self.button(root, "登录 Codex ↗", self.login)
        self.bg_btn = self.button(root, "背景", self.menu)
        self.popup = tk.Menu(root, tearoff=False)
        self.popup.add_command(label="选择背景图片…", command=self.choose)
        self.popup.add_command(label="恢复默认背景", command=lambda: self.change(""))
        self.canvas.bind("<Button-1>", self.start_drag)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.end_drag)
        self.canvas.bind("<Button-3>", lambda e: self.popup.tk_popup(e.x_root, e.y_root))
        root.bind("<Control-b>", lambda e: self.choose())
        self.popup.add_separator()
        self.popup.add_command(label="隐藏到托盘", command=self.hide)
        self.popup.add_command(label="退出 Codex Pulse", command=self.close)
        root.bind("<Escape>", lambda e: self.hide())
        root.bind("<Control-o>", lambda e: self.open())
        root.bind("<Control-m>", lambda e: self.toggle())
        root.protocol("WM_DELETE_WINDOW", self.hide)
        self.tray_commands = deque()
        self.tray = None
        self.tray_ready = False
        try:
            cls = win32gui.WNDCLASS()
            cls.hInstance = win32api.GetModuleHandle(None)
            cls.lpszClassName = TRAY_CLASS
            cls.lpfnWndProc = self.tray_message
            atom = win32gui.RegisterClass(cls)
            self.tray = win32gui.CreateWindow(atom, TRAY_CLASS, 0, 0, 0, 0, 0, 0, 0, cls.hInstance, None)
            self.add_tray()
            root.after(150, self.run_tray_commands)
        except pywintypes.error:
            self.tray_ready = False
        self.data = {}
        self.layout()
        root.deiconify()
        self.fetch()

    def px(self, size):
        return round(size * self.scale)

    def menu(self):
        self.popup.tk_popup(self.bg_btn.winfo_rootx(), self.bg_btn.winfo_rooty()+self.bg_btn.winfo_height())

    def choose(self):
        path = filedialog.askopenfilename(parent=self.root, title="选择浮窗背景",
            filetypes=[("本地图片", "*.jpg *.jpeg *.png *.bmp")])
        if path:
            self.change(path)

    def change(self, path):
        try:
            photo = background(path or DEFAULT_BG, self.width, self.height)
        except (OSError, ValueError, pywintypes.com_error, tk.TclError):
            messagebox.showwarning("无法打开图片", "请选择本地 JPG、PNG 或 BMP，最大 32 MB、5000 万像素。", parent=self.root)
            return
        self.path, self.photo = path, photo
        self.save()
        self.render()

    def button(self, parent, text, command, size=12):
        b = tk.Button(parent, text=text, command=command, cursor="hand2", relief="flat",
                      fg=INK, bg=TOOLBAR, activebackground="#cbd8e5", activeforeground=INK,
                      bd=0, highlightthickness=1, highlightbackground=TOOLBAR, highlightcolor=PRIMARY,
                      padx=self.px(6), pady=self.px(2), font=("Microsoft YaHei UI", -self.px(size), "bold"))
        return b

    def move(self, x, y):
        left, top, right, bottom = self.work
        self.x = max(left, min(x, right - self.width))
        self.y = max(top, min(y, bottom - self.height))
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

    def layout(self):
        self.height = self.px(52 if self.compact else 218)
        self.root.attributes("-topmost", self.pinned)
        self.pin_btn.configure(text="已置顶" if self.pinned else "置顶", fg=PRIMARY if self.pinned else INK)
        self.quit_btn.place(x=self.px(279), y=self.px(10), width=self.px(26), height=self.px(30))
        self.fold_btn.place(x=self.px(231), y=self.px(10), width=self.px(48), height=self.px(30))
        if self.compact:
            self.bg_btn.place(x=self.px(187), y=self.px(10), width=self.px(44), height=self.px(30))
            for btn in (self.pin_btn, self.open_btn):
                btn.place_forget()
        else:
            self.pin_btn.place(x=self.px(177), y=self.px(10), width=self.px(54), height=self.px(30))
            self.bg_btn.place(x=self.px(133), y=self.px(10), width=self.px(44), height=self.px(30))
            self.open_btn.place(x=self.px(245), y=self.px(148), width=self.px(58), height=self.px(29))
        self.photo = None
        for src in ([self.path, DEFAULT_BG] if self.path else [DEFAULT_BG]):
            try:
                self.photo = background(src, self.width, self.height)
                break
            except (OSError, ValueError, pywintypes.com_error, tk.TclError):
                continue
        self.fold_btn.configure(text="展开" if self.compact else "收起")
        self.move(self.x, self.y)
        self.root.update_idletasks()
        hwnd = win32gui.GetParent(self.root.winfo_id())
        radius = self.px(28)
        region = win32gui.CreateRoundRectRgn(0, 0, self.width+1, self.height+1, radius, radius)
        win32gui.SetWindowRgn(hwnd, region, True)
        self.render()

    def save(self):
        try:
            PREFS.write_text(json.dumps([self.x, self.y, self.pinned, self.compact, self.path]), "utf-8")
        except OSError:
            messagebox.showwarning("保存失败", "请检查目录权限", parent=self.root)

    def start_drag(self, event):
        self.offset = event.x_root - self.x, event.y_root - self.y
        self.dragged = False

    def drag(self, event):
        self.dragged = True
        self.move(event.x_root - self.offset[0], event.y_root - self.offset[1])

    def end_drag(self, event):
        if self.dragged:
            self.save()
        elif self.compact:
            self.open()

    def pin(self):
        self.pinned = not self.pinned
        self.layout()
        self.save()

    def toggle(self):
        self.compact = not self.compact
        self.layout()
        self.save()

    def open(self):
        webbrowser.open(launch.url)

    def login(self):
        info = self.data.get("login")
        if not info or info["busy"]:
            return
        if info["download"] and not messagebox.askokcancel(
                "官方 Codex 登录", "需要从 OpenAI 官方 GitHub 下载约 140 MB 的登录组件。校验后将打开浏览器，登录本机 Codex。"):
            return
        from urllib.request import Request
        body = json.dumps({"download": info["download"]}).encode()
        request = Request(launch.url + "api/login", body,
                          {"Content-Type": "application/json", "X-Pulse": "1"})
        try:
            with launch.opener.open(request, timeout=3) as response:
                self.data = json.load(response)
            self.render()
        except (OSError, ValueError):
            messagebox.showwarning("登录", "无法启动登录，请打开看板重试。")

    def fetch(self):
        self.future = self.pool.submit(read_status)
        self.root.after(100, self.finish)

    def finish(self):
        if not self.future.done():
            self.root.after(100, self.finish)
            return
        try:
            self.data = self.future.result()
        except (OSError, RuntimeError, ValueError):
            self.data = {"usage_errors": ["服务未连接，正在重试"]}
        self.render()
        self.root.after(2000 if self.data.get('login') else 15000, self.fetch)

    def render(self):
        d = self.data
        preview = d.get("tibo_reset")
        radar = d.get("radar_state", "checking")
        hint = {"online": "暂无重置预告", "checking": "正在同步",
                "partial": "部分来源可用，自动重试中",
                "disabled": "监控已关闭", "offline": "连接中断，自动重试中"}[radar]
        if radar == "partial" and any(f["name"] == "Tibo · 公开动态" and f["error"] for f in d["feeds"]):
            hint = "仅有重置记录，预告源重试中"
        if radar == "offline":
            last = max((f["success"] or 0 for f in d["feeds"]), default=0)
            if last:
                hint = "重试中 · 上次成功 " + time.strftime("%m/%d %H:%M", time.localtime(last))
        if not d:
            hint = "正在连接看板"
        if preview:
            hint = "有预告，具体时间待定"
            if preview["at"]:
                when = time.strftime("%m/%d %H:%M", time.localtime(preview["at"]))
                hint = f"{when}{preview['suffix']}重置"
            hint += " · " + preview.get("audience", "套餐待确认")
            if radar != "online":
                hint = "缓存 · " + hint
        p = self.px
        canvas = self.canvas
        canvas.delete("all")
        if self.photo:
            canvas.create_image(0, 0, anchor="nw", image=self.photo)
        # 只按背景明暗切换前景色，不修改图片。
        light = False
        if self.photo:
            samples = [self.photo.get(self.width*i//10, self.height*j//6)
                       for i in range(1, 10) for j in range(1, 6)]
            light = sum(.299*r + .587*g + .114*b for r, g, b in samples) > 145*len(samples)
        ink = {FG: INK, MUTED: "#334455", ACCENT: PRIMARY, "#ffdc93": "#802300"} if light else {}
        canvas.create_line(*[p(n) for n in (14,25,19,25,23,16,27,33,31,22,33,25,36,25)],
                           fill=ink.get(ACCENT, ACCENT), width=p(2), joinstyle="round")
        def label(x, y, text, size=12, color=MUTED, bold=False, anchor="w"):
            canvas.create_text(p(x), p(y), text=text, fill=ink.get(color, color), anchor=anchor,
                               font=("Microsoft YaHei UI", -p(size), "bold" if bold else "normal"))

        w = next(iter(d.get("windows", [])), None)
        state = "暂无额度" if d else "连接中"
        stale = d.get("stale", False)
        if w:
            pct = w["remaining_pct"]
            timer = countdown(w["reset_at"] - time.time())
            stale = stale and w["scope"] != "manual"
            state = f"{pct:g}%   ·   " + ("缓存读数" if stale else timer)
        dual = len(d.get("windows", [])) > 1
        login = d.get("login")
        self.login_btn.place_forget()
        if self.compact:
            if login and not w:
                state = "展开登录 Codex"
            if dual:
                state = "  ".join(x["label"].replace("额度", "").replace(" ", "") +
                                  " " + compact_pct(x["remaining_pct"]) for x in d["windows"][:2])
                if stale:
                    state = "缓存 " + state
            label(43, 25, state, 11 if dual else 13, FG, True)
            return
        label(41, 25, "Codex Pulse", 13, FG, True)
        label(17, 192, "Tibo · "+hint, 10 if preview else 12, "#ffdc93" if preview else FG, True)
        if login and not w:
            label(18, 73, "连接你的 Codex", 19, FG, True)
            label(18, 111, login["message"] if login["supported"] else "请先安装官方 Codex CLI")
            self.login_btn.configure(text="等待中…" if login["busy"] else "登录 Codex ↗",
                                     state="disabled" if login["busy"] or not login["supported"] else "normal")
            self.login_btn.place(x=p(15), y=p(143), width=p(130), height=p(32))
            return
        if not w:
            label(18, 79, state, 20, FG, True)
            label(18, 122, " · ".join(d.get("usage_errors", []))[:21])
            return
        bar, warning = ("#496e91", "#b54716") if light else (ACCENT, "#ffbf83")
        if dual:
            for i, x in enumerate(d["windows"][:2]):
                y = 59 + i*37
                value = x["remaining_pct"]
                label(18, y, f"{x['label']}  {value:g}%", 13, FG, True)
                label(296, y, countdown(x["reset_at"] - time.time())+" 后刷新", 12, FG, True, anchor="e")
                canvas.create_rectangle(p(18), p(y+12), p(296), p(y+17), fill="#cbd5df" if light else "#536376", outline="")
                canvas.create_rectangle(p(18), p(y+12), p(18+278*value/100), p(y+17),
                                        fill=bar if value>15 else warning, outline="")
        else:
            label(17, 73, f"{pct:g}%", 35, FG, True)
            label(298, 75, "自然刷新  "+timer, 13, FG, True, anchor="e")
            canvas.create_rectangle(p(18), p(104), p(296), p(111), fill="#cbd5df" if light else "#536376", outline="")
            canvas.create_rectangle(p(18), p(104), p(18+278*pct/100), p(111), fill=bar if pct>15 else warning, outline="")
        cards = d["official_cards"]
        plan = (d.get("plan") or "").upper()[:14]
        source = f"官方卡 {cards} 张" if cards is not None else f"台账 {d['available_cards']} 张"
        focus = "关注" + w["label"].replace("额度", "") if dual else w["label"]
        info = " · ".join(filter(None, [plan, focus, source, "缓存" if stale else ""]))
        label(18, 129, info, 12, FG, True)
        rec = w["advice"]
        budget = rec.get("daily_budget_pct")
        title = rec["title"]
        if title == "按预算使用" and budget is not None:
            title = f"24 小时建议用量 {budget:.1f}%"
        elif rec["reason"].startswith("正在积累"):
            title = "消耗速率采样中"
        if login and stale:
            self.login_btn.configure(text="等待中…" if login["busy"] else "重新登录 Codex ↗",
                                     state="disabled" if login["busy"] else "normal")
            self.login_btn.place(x=p(15), y=p(143), width=p(150), height=p(32))
        elif d.get("missing_window"):
            short = f"24h 建议 {budget:.1f}%" if title.startswith("24 小时") else title
            label(18, 159, d["missing_window"].split("，")[0]+" · "+short, 11, "#ffdc93", True)
        else:
            label(18, 159, title, 13, ACCENT, True)

    def add_tray(self):
        try:
            icon = win32gui.LoadIcon(0, wc.IDI_APPLICATION)
            flags = win32gui.NIF_ICON | win32gui.NIF_MESSAGE | win32gui.NIF_TIP
            win32gui.Shell_NotifyIcon(win32gui.NIM_ADD, (
                self.tray, 1, flags, TRAY_EVENT, icon, "Codex Pulse · 双击显示，右键退出"))
            self.tray_ready = True
        except pywintypes.error:
            self.tray_ready = False
            self.restore()

    def hide(self):
        if self.tray and not self.tray_ready:
            self.add_tray()
        if self.tray_ready:
            self.root.withdraw()
        else:
            messagebox.showwarning("Codex Pulse", "系统托盘不可用，已保留浮窗。可右键浮窗退出。")

    def restore(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def run_tray_commands(self):
        # A native window callback must not re-enter Tcl while Tk is dispatching events.
        while self.tray_commands:
            self.tray_commands.popleft()()
            if self.tray is None:
                return
        self.root.after(150, self.run_tray_commands)

    def tray_message(self, hwnd, msg, wp, lp):
        if msg == TASKBAR_CREATED:
            self.tray_commands.append(self.add_tray)
        elif msg == SHOW_WIDGET or (msg == TRAY_EVENT and lp == wc.WM_LBUTTONDBLCLK):
            self.tray_commands.append(self.restore)
        elif msg == wc.WM_COMMAND and lp == 0 and wp in (1, 2, 3):
            self.tray_commands.append((self.restore, self.open, self.close)[wp-1])
        elif msg == TRAY_EVENT and lp == wc.WM_RBUTTONUP:
            menu = win32gui.CreatePopupMenu()
            try:
                win32gui.AppendMenu(menu, wc.MF_STRING, 1, "显示浮窗")
                win32gui.AppendMenu(menu, wc.MF_STRING, 2, "打开看板")
                win32gui.AppendMenu(menu, wc.MF_STRING, 3, "退出 Codex Pulse")
                try:
                    win32gui.SetForegroundWindow(hwnd)
                except pywintypes.error:
                    pass
                x, y = win32gui.GetCursorPos()
                win32gui.TrackPopupMenu(menu, wc.TPM_RIGHTBUTTON, x, y, 0, hwnd, None)
                win32gui.PostMessage(hwnd, wc.WM_NULL, 0, 0)
            finally:
                win32gui.DestroyMenu(menu)
        else:
            return win32gui.DefWindowProc(hwnd, msg, wp, lp)
        return 0

    def close(self):
        if self.tray:
            try:
                win32gui.Shell_NotifyIcon(win32gui.NIM_DELETE, (self.tray, 1))
            except pywintypes.error:
                pass
            win32gui.DestroyWindow(self.tray)
            self.tray = None
        self.pool.shutdown(wait=False)
        self.root.destroy()


if __name__ == "__main__":
    ctypes.windll.user32.SetProcessDPIAware()
    # Keep the handle alive while Tk starts, before the window can be found.
    instance = win32event.CreateMutex(None, False, rf"Local\CodexPulse.Widget.{launch.port}")
    already_running = win32api.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    previous = win32gui.FindWindow(None, TITLE)
    tray = win32gui.FindWindow(TRAY_CLASS, TRAY_CLASS)
    if tray:
        win32gui.PostMessage(tray, SHOW_WIDGET, 0, 0)
    elif previous:
        win32gui.BringWindowToTop(previous)
    elif not already_running:
        root = tk.Tk()
        try:
            widget = Widget(root)
            root.mainloop()
            if launch.server is not None:
                launch.server.should_exit = True
        except Exception as error:
            messagebox.showerror("Codex Pulse", str(error))
