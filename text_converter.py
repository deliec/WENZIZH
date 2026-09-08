# -*- coding: utf-8 -*-
"""
文字转换助手
在任意程序（游戏、聊天框等）中输入触发词，自动替换为对应文字。

工作原理：
  纯键盘钩子实现，在所有程序中都能工作（包括游戏）。
  - 字母触发词（nh=你好）：直接匹配键盘输入
  - 中文触发词（你好=您好）：自动转换为拼音（nihao），打拼音即可触发
  - 混合触发词（v5好=威武）：中文部分转拼音，字母保留（v5hao）

依赖：pip install keyboard pyperclip pypinyin
"""

import json
import os
import queue
import threading
import time
import ctypes
import ctypes.wintypes as wintypes
import tkinter as tk
from tkinter import filedialog, messagebox

import keyboard
import pyperclip

try:
    from pypinyin import lazy_pinyin, Style
    PYPINYIN_OK = True
except Exception:
    PYPINYIN_OK = False

# ═══════════════════════════════════════════════════════════════
# 常量
# ═══════════════════════════════════════════════════════════════
HOTKEY_TOGGLE = "f9"    # 开启/关闭转换
HOTKEY_HIDE = "f10"     # 隐藏/显示窗口
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

FONT = ("Microsoft YaHei UI", 10)
FONT_BIG = ("Microsoft YaHei UI", 12)
FONT_TITLE = ("Microsoft YaHei UI", 14, "bold")

# 调色板
C_TITLEBAR    = "#1E293B"   # 标题栏背景（slate-800）
C_TITLE_TEXT  = "#F1F5F9"   # 标题文字
C_BTN_IDLE    = "#94A3B8"   # 标题栏按钮文字
C_BTN_HOVER   = "#334155"   # 最小化/最大化 hover 背景
C_CLOSE_HOVER = "#EF4444"   # 关闭 hover 背景
C_BODY        = "#F8FAFC"   # 主背景
C_CARD        = "#FFFFFF"   # 卡片/编辑区背景
C_PRIMARY     = "#6366F1"   # 主色按钮（indigo-500）
C_PRIMARY_DK  = "#4F46E5"   # 主色 hover
C_DANGER      = "#EF4444"   # 危险/关闭
C_TEXT        = "#1E293B"   # 主文字
C_MUTED       = "#64748B"   # 次要文字
C_STATUS      = "#E2E8F0"   # 状态栏背景
C_BORDER      = "#CBD5E1"   # 边框

MAX_BUFFER = 40  # 输入缓冲区最大长度

HEADER = f"""\
# ═════════════ 文字转换助手 使用说明 ═════════════
#
# 每行一条规则：触发词=转换文字
#
# 【触发词类型】
#   字母触发词：  nh=你好        打 nh 自动变成 你好
#   中文触发词：  你好=您好      自动转拼音→打 nihao 变成 您好
#   混合触发词：  v5好=威武      自动转拼音→打 v5hao 变成 威武
#   拼音触发词：  nihao=您好    直接写拼音也可以
#
# 【开关】
#   {HOTKEY_TOGGLE.upper()} = 开启/关闭转换
#   {HOTKEY_HIDE.upper()} = 隐藏/显示窗口
#
# 【输出方式】
#   默认用剪贴板粘贴输出（兼容性最好，会短暂占用剪贴板并自动恢复）
#   勾选"游戏直接输入"改用 SendInput 直接注入（不占剪贴板，部分游戏更兼容）
#
# 【多行/特殊符号】
#   \\n 换行     例：dy=第一行\\n第二行
#   \\t 制表符   例：tp=姓名\\t年龄
#   \\\\ 反斜杠   例：path=C:\\\\new
#
# 【注意】
#   1. 转换时请切到英文键盘（关掉输入法），打拼音触发。
#      字母触发词（如 nh）不受影响。
#   2. 触发词不要互为前缀（如同时有 a=爱 和 ab=啊，则 ab 不会触发）
#   3. # 开头的行为注释，不参与转换
#   4. 修改规则后点"保存"立即生效
# ═════════════════════════════════════════════════
"""

DEFAULT_TEXT = HEADER + """
nh=你好
zj=再见
nihao=您好
xiexie=非常感谢
"""

# ═══════════════════════════════════════════════════════════════
# Unicode 直接注入（SendInput，不占用剪贴板）
# ═══════════════════════════════════════════════════════════════
_INPUT_KEYBOARD = 1
_KEYEVENTF_UNICODE = 0x0004
_KEYEVENTF_KEYUP = 0x0002


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [("type", wintypes.DWORD), ("_u", _INPUT_UNION)]


def _type_unicode(text):
    """通过 SendInput 直接注入 Unicode 文字（不占用剪贴板）。"""
    user32 = ctypes.windll.user32
    for ch in text:
        code = ord(ch)
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.ki.wVk = 0
        inp.ki.wScan = code
        inp.ki.dwFlags = _KEYEVENTF_UNICODE
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
        inp.ki.dwFlags = _KEYEVENTF_UNICODE | _KEYEVENTF_KEYUP
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))
    time.sleep(0.02)


# ═══════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════
def _chinese_to_pinyin(text):
    """中文转拼音（无声调，连续），非中文字符保留原样。"""
    if not PYPINYIN_OK:
        return text.lower()
    result = []
    for seg in lazy_pinyin(text, style=Style.NORMAL):
        result.append(seg.lower())
    return "".join(result)


def _normalize_trigger(trigger):
    """将触发词归一化为匹配用的小写字符串。
    中文字符自动转拼音，字母/数字保留。"""
    if trigger.isascii():
        return trigger.lower()
    # 混合：逐字符处理，中文转拼音，非中文保留
    parts = []
    i = 0
    while i < len(trigger):
        ch = trigger[i]
        if ord(ch) > 127:
            # 连续的中文字符一起转拼音
            j = i
            while j < len(trigger) and ord(trigger[j]) > 127:
                j += 1
            parts.append(_chinese_to_pinyin(trigger[i:j]))
            i = j
        else:
            parts.append(ch.lower())
            i += 1
    return "".join(parts)


def _unescape_rule_value(v):
    """规则值反转义：\\n 换行、\\t 制表符、\\\\ 字面反斜杠。"""
    PH = "\x00"
    return (v.replace("\\\\", PH)
             .replace("\\n", "\n")
             .replace("\\t", "\t")
             .replace("\\r", "\r")
             .replace(PH, "\\"))


# ═══════════════════════════════════════════════════════════════
# 主应用
# ═══════════════════════════════════════════════════════════════
class TextConverterApp:
    def __init__(self, root):
        self.root = root
        self.rules = {}           # 归一化触发词 -> 替换文字
        self.rule_keys = []       # 按长度降序排列的触发词
        self.buffer = ""           # 输入缓冲区
        self.enabled = False      # 转换开关
        self.injecting = False    # 正在注入按键（避免自身注入被钩子捕获）
        self.gui_focused = False  # 本窗口获得焦点时暂停转换
        self.game_mode = False     # 游戏直接输入模式
        self.ui_queue = queue.Queue()
        self._flash_after = None
        self._move_x = None
        self._move_y = None
        self._maximized = True
        self._prev_geom = None  # 还原前的窗口尺寸

        root.overrideredirect(True)  # 移除原生标题栏
        root.configure(bg=C_TITLEBAR)

        root.bind("<FocusIn>", lambda e: setattr(self, "gui_focused", True))
        root.bind("<FocusOut>", lambda e: setattr(self, "gui_focused", False))

        self._build_ui()
        self._apply_maximize(True)  # 初始最大化（btn_max 已创建）
        self._load_config()
        self.parse_rules()
        self.update_status()

        keyboard.add_hotkey(HOTKEY_TOGGLE, self.toggle_enabled)
        keyboard.add_hotkey(HOTKEY_HIDE, lambda: self.ui_queue.put(("window", None)))
        keyboard.on_press(self.on_key)

        root.after(100, lambda: root.focus_force())
        root.after(200, self._apply_rounded_corners)
        root.after(50, self.poll_queue)

    # ────────────────── 界面 ──────────────────
    def _build_ui(self):
        # ── 自定义标题栏（深色，可拖拽，带最小化/最大化/关闭按钮） ──
        title_bar = tk.Frame(self.root, bg=C_TITLEBAR, height=40)
        title_bar.pack(fill="x")
        title_bar.pack_propagate(False)

        tk.Label(title_bar, text="文字转换助手", font=("Microsoft YaHei UI", 11, "bold"),
                 bg=C_TITLEBAR, fg=C_TITLE_TEXT).pack(side="left", padx=14)

        # 关闭按钮
        tk.Button(title_bar, text="\u2715", command=self.on_close,
                  font=("Microsoft YaHei UI", 9), bg=C_TITLEBAR, fg=C_BTN_IDLE,
                  relief="flat", bd=0, padx=14, pady=4,
                  activebackground=C_CLOSE_HOVER, activeforeground="#FFFFFF",
                  cursor="hand2").pack(side="right")
        # 最大化/还原按钮
        self.btn_max = tk.Button(title_bar, text="\u25A1", command=self.toggle_maximize,
                                 font=("Microsoft YaHei UI", 9), bg=C_TITLEBAR, fg=C_BTN_IDLE,
                                 relief="flat", bd=0, padx=14, pady=4,
                                 activebackground=C_BTN_HOVER, activeforeground="#FFFFFF",
                                 cursor="hand2")
        self.btn_max.pack(side="right")
        # 最小化按钮
        tk.Button(title_bar, text="\u2014", command=self.minimize_window,
                  font=("Microsoft YaHei UI", 9), bg=C_TITLEBAR, fg=C_BTN_IDLE,
                  relief="flat", bd=0, padx=14, pady=4,
                  activebackground=C_BTN_HOVER, activeforeground="#FFFFFF",
                  cursor="hand2").pack(side="right")

        # 拖拽移动窗口（双击标题栏 = 最大化/还原）
        title_bar.bind("<Button-1>", self._start_move)
        title_bar.bind("<B1-Motion>", self._on_move)
        title_bar.bind("<Double-Button-1>", lambda e: self.toggle_maximize())
        for child in title_bar.winfo_children():
            if isinstance(child, tk.Label):
                child.bind("<Button-1>", self._start_move)
                child.bind("<B1-Motion>", self._on_move)
                child.bind("<Double-Button-1>", lambda e: self.toggle_maximize())

        # ── 按钮栏 ──
        bar = tk.Frame(self.root, bg=C_BODY)
        bar.pack(fill="x", padx=12, pady=(8, 6))

        def flat_btn(parent, text, cmd, bg=C_CARD, fg=C_TEXT):
            b = tk.Button(parent, text=text, command=cmd, font=FONT, width=8,
                          relief="flat", bg=bg, fg=fg,
                          activebackground=bg, activeforeground=fg,
                          cursor="hand2", bd=0, padx=10, pady=5)
            return b

        flat_btn(bar, "导入", self.import_rules).pack(side="left", padx=(0, 5))
        flat_btn(bar, "导出", self.export_rules).pack(side="left", padx=(0, 5))
        flat_btn(bar, "保存", self.save_config, bg=C_PRIMARY, fg="#FFFFFF").pack(side="left", padx=(0, 14))

        self.btn_toggle = flat_btn(bar, "开启转换", self.toggle_enabled,
                                   bg=C_PRIMARY, fg="#FFFFFF")
        self.btn_toggle.pack(side="right", padx=(5, 0))
        flat_btn(bar, "隐藏窗口", self.toggle_window).pack(side="right", padx=(0, 5))

        # 选项栏
        opts = tk.Frame(self.root, bg=C_BODY)
        opts.pack(fill="x", padx=12, pady=(0, 6))
        self.var_game = tk.BooleanVar(value=False)
        tk.Checkbutton(opts, text="游戏直接输入（不占剪贴板，部分游戏更兼容）",
                       font=FONT, variable=self.var_game, bg=C_BODY,
                       command=lambda: self.save_config(silent=True)).pack(side="left")
        if not PYPINYIN_OK:
            tk.Label(opts, text="⚠ 缺少 pypinyin，中文触发词不可用（pip install pypinyin）",
                     font=FONT, bg=C_BODY, fg=C_DANGER).pack(side="left")

        # 文本编辑区
        tf = tk.Frame(self.root, bg=C_BODY)
        tf.pack(fill="both", expand=True, padx=12, pady=(0, 6))
        self.text = tk.Text(tf, font=FONT_BIG, undo=True, wrap="word",
                            bg=C_CARD, relief="flat", bd=0,
                            padx=14, pady=12, insertbackground=C_TEXT)
        sb = tk.Scrollbar(tf, command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        # 状态栏
        self.status = tk.Label(self.root, anchor="w", font=FONT,
                               bg=C_STATUS, fg=C_MUTED, padx=12, pady=7)
        self.status.pack(fill="x", side="bottom")

    # ────────────────── 规则解析 ──────────────────
    def parse_rules(self):
        rules = {}
        for line in self.text.get("1.0", "end").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            key, val = s.split("=", 1)
            key, val = key.strip(), val.strip()
            if not key or not val:
                continue
            norm = _normalize_trigger(key)
            if not norm:
                continue
            rules[norm] = _unescape_rule_value(val)
        self.rules = rules
        self.rule_keys = sorted(rules.keys(), key=len, reverse=True)

    # ────────────────── 键盘钩子 ──────────────────
    def on_key(self, event):
        """全局键盘按下回调：缓冲输入字符，检测触发词匹配。"""
        if self.injecting or not self.enabled or self.gui_focused:
            return

        # 有修饰键（Ctrl/Alt/Win）时清空缓冲（用户在做快捷键操作）
        if keyboard.is_pressed("ctrl") or keyboard.is_pressed("alt") or keyboard.is_pressed("win"):
            self.buffer = ""
            return

        name = event.name or ""

        # 退格：从缓冲区删除最后一个字符
        if name == "backspace":
            if self.buffer:
                self.buffer = self.buffer[:-1]
            return

        # 单个字母数字字符：加入缓冲区
        if len(name) == 1 and name.isalnum():
            self.buffer = (self.buffer + name.lower())[-MAX_BUFFER:]
            self._try_match()
            return

        # 其他键（空格/回车/方向键等）：清空缓冲区
        self.buffer = ""

    def _try_match(self):
        """检查缓冲区末尾是否匹配任何触发词。"""
        if not self.buffer or not self.rule_keys:
            return
        for key in self.rule_keys:
            if self.buffer.endswith(key):
                # 匹配成功：交给主线程执行替换
                self.ui_queue.put(("convert", (key, self.rules[key])))
                self.buffer = ""
                return

    # ────────────────── 执行替换 ──────────────────
    def _do_replace(self, trigger, replacement):
        """删除已输入的触发词，输出替换文字。"""
        self.injecting = True
        time.sleep(0.02)
        try:
            # 1. 回删触发词
            n = len(trigger)
            for _ in range(n):
                keyboard.send("backspace")
                time.sleep(0.01)

            # 2. 输出替换文字
            if self.game_mode:
                # 直接注入 Unicode（不占剪贴板）
                _type_unicode(replacement)
            else:
                # 剪贴板粘贴（兼容性最好）
                old_clip = None
                try:
                    old_clip = pyperclip.paste()
                except Exception:
                    pass
                pyperclip.copy(replacement)
                time.sleep(0.05)
                keyboard.send("ctrl+v")
                time.sleep(0.15)
                # 恢复原剪贴板
                if old_clip is not None:
                    try:
                        pyperclip.copy(old_clip)
                    except Exception:
                        pass
        finally:
            self.injecting = False

    # ────────────────── 窗口拖拽 / 圆角 ──────────────────
    def _start_move(self, e):
        self._move_x = e.x_root - self.root.winfo_x()
        self._move_y = e.y_root - self.root.winfo_y()

    def _on_move(self, e):
        if self._move_x is not None:
            x = e.x_root - self._move_x
            y = e.y_root - self._move_y
            self.root.geometry(f"+{x}+{y}")

    def minimize_window(self):
        """最小化窗口（overrideredirect 下用 Win32 API）。"""
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            ctypes.windll.user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        except Exception:
            self.root.withdraw()
        self.gui_focused = False

    def _apply_rounded_corners(self):
        """给窗口应用圆角。优先用 Windows 11 DWM，否则用 GDI 区域。"""
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            if not hwnd:
                hwnd = self.root.winfo_id()
            # 优先尝试 Windows 11 DWM 圆角
            try:
                DWMWA_WINDOW_CORNER_PREFERENCE = 33
                DWMWCP_ROUND = 2
                result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                    ctypes.byref(ctypes.c_int(DWMWCP_ROUND)),
                    ctypes.sizeof(ctypes.c_int))
                if result == 0:
                    return  # DWM 成功
            except Exception:
                pass
            # DWM 不可用，用 GDI 区域圆角（兼容 Windows 10 及更早）
            w = self.root.winfo_width()
            h = self.root.winfo_height()
            r = 14
            region = ctypes.windll.gdi32.CreateRoundRectRgn(
                0, 0, w + 1, h + 1, r * 2, r * 2)
            ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
        except Exception:
            pass

    # ────────────────── 开关 / 窗口 ──────────────────
    def toggle_enabled(self):
        self.enabled = not self.enabled
        self.buffer = ""
        self.btn_toggle.config(text="关闭转换" if self.enabled else "开启转换",
                               bg=C_DANGER if self.enabled else C_PRIMARY)
        self.update_status()

    def toggle_window(self):
        if self.root.winfo_viewable():
            self.root.withdraw()
            self.gui_focused = False
        else:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.root.after(200, self._apply_rounded_corners)

    def toggle_maximize(self):
        """最大化 / 还原切换。"""
        self._apply_maximize(not self._maximized)

    def _apply_maximize(self, maximize):
        """设置窗口为最大化或还原。"""
        if maximize:
            if not self._maximized:
                self._prev_geom = self.root.geometry()
            self._maximized = True
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            self.root.geometry(f"{sw}x{sh}+0+0")
            self.btn_max.config(text="\u29C9")  # 双方框图标 = 还原
        else:
            self._maximized = False
            if self._prev_geom:
                self.root.geometry(self._prev_geom)
            else:
                self.root.geometry("900x650")
                # 居中
                sw = self.root.winfo_screenwidth()
                sh = self.root.winfo_screenheight()
                x = (sw - 900) // 2
                y = (sh - 650) // 2
                self.root.geometry(f"900x650+{x}+{y}")
            self.btn_max.config(text="\u25A1")  # 单方框图标 = 最大化
        self.root.after(200, self._apply_rounded_corners)

    # ────────────────── 导入 / 导出 / 保存 ──────────────────
    def import_rules(self):
        path = filedialog.askopenfilename(
            title="导入规则",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
            self.text.delete("1.0", "end")
            self.text.insert("1.0", content)
            self.parse_rules()
            self.update_status()
        except Exception as e:
            messagebox.showerror("导入失败", str(e))

    def export_rules(self):
        path = filedialog.asksaveasfilename(
            title="导出规则",
            defaultextension=".txt",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.text.get("1.0", "end"))
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def save_config(self, silent=False):
        self.game_mode = self.var_game.get()
        cfg = {
            "rules_text": self.text.get("1.0", "end-1c"),
            "game_mode": self.game_mode,
        }
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self.parse_rules()
            self.update_status()
            if not silent:
                self._flash_status("已保存", "#10B981")
        except Exception as e:
            if not silent:
                messagebox.showerror("保存失败", str(e))

    def _load_config(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            self.text.delete("1.0", "end")
            self.text.insert("1.0", cfg.get("rules_text", DEFAULT_TEXT))
            self.var_game.set(cfg.get("game_mode", False))
            self.game_mode = self.var_game.get()
        except Exception:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", DEFAULT_TEXT)

    # ────────────────── 状态栏 ──────────────────
    def update_status(self):
        on = "● 已开启" if self.enabled else "○ 已关闭"
        n = len(self.rules)
        mode = "游戏模式" if self.game_mode else "粘贴模式"
        self.status.config(text=f"{on}  |  规则 {n} 条  |  {mode}  |  "
                                f"{HOTKEY_TOGGLE.upper()} 开关  {HOTKEY_HIDE.upper()} 隐藏")

    def _flash_status(self, msg, color=C_PRIMARY):
        if self._flash_after:
            self.root.after_cancel(self._flash_after)
        self.status.config(text=msg, fg=color)
        self._flash_after = self.root.after(1500, self.update_status)

    # ────────────────── 消息循环 ──────────────────
    def poll_queue(self):
        try:
            while True:
                item = self.ui_queue.get_nowait()
                if item[0] == "convert":
                    trigger, replacement = item[1]
                    threading.Thread(target=self._do_replace,
                                     args=(trigger, replacement),
                                     daemon=True).start()
                elif item[0] == "window":
                    self.toggle_window()
        except queue.Empty:
            pass
        self.root.after(50, self.poll_queue)

    def on_close(self):
        self.enabled = False
        keyboard.unhook_all()
        self.root.destroy()


def main():
    root = tk.Tk()
    TextConverterApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
