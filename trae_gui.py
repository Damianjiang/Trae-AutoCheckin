# -*- coding: utf-8 -*-
"""WorkTrae · Trae / WorkBuddy 自动签到桌面面板（零依赖 tkinter / ttk）

给不想碰环境变量和命令行的用户使用（原生 ttk 控件，无自绘装饰）：
  • 「账号」：一键读取本机 Trae / TRAE SOLO 登录态，也可手动增删改多个账号
  • 「设置」：每天定时签到（默认 00:02）、失败自动补签、推送、设备密钥、机器人接口
  • 「WebUI」：开启浏览器管理面板（多用户 / 权限 / IP 风控），并直接管理 WebUI 用户
  • 「运行日志」：实时显示签到过程，并落盘到 logs/ 便于排查
  • 支持浅色 / 深色主题切换

签到逻辑仍由 trae_checkin.py 完成，本面板只负责配置、调度与展示：
  配置 -> TRAE_CONFIG(JSON) 环境变量 -> 子进程运行 trae_checkin.py

双击同目录的「启动签到面板.vbs」即可打开本面板。
"""
import base64
import ctypes
import hashlib
import json
import copy
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import paths
import secure_store

UI_FONT = 'Microsoft YaHei UI' if os.name == 'nt' else 'TkDefaultFont'
MONO_FONT = 'Consolas' if os.name == 'nt' else 'TkFixedFont'

THEMES = {
    'light': {
        'bg': '#f0f0f0', 'fg': '#1f1f1f', 'panel': '#ffffff', 'border': '#c8c8c8',
        'muted': '#666666', 'accent': '#0b57d0', 'sel': '#cce4f7',
        'log_bg': '#ffffff', 'log_fg': '#1f1f1f', 'log_dim': '#666666',
        'ok': '#1a7f37', 'err': '#cf222e', 'warn': '#9a6700',
    },
    'dark': {
        'bg': '#2b2b2b', 'fg': '#f0f0f0', 'panel': '#333333', 'border': '#555555',
        'muted': '#aaaaaa', 'accent': '#6ca0ff', 'sel': '#3d5a80',
        'log_bg': '#1e1e1e', 'log_fg': '#e6e6e6', 'log_dim': '#9a9a9a',
        'ok': '#4ec97a', 'err': '#ff6b6b', 'warn': '#e0b84a',
    },
}
# ══════════════════════════════════════════════════════════════
# 常量与路径
# ══════════════════════════════════════════════════════════════
HERE = os.path.dirname(os.path.abspath(__file__))
CHECKIN_SCRIPT = os.path.join(HERE, 'trae_checkin.py')
WB_CHECKIN_SCRIPT = os.path.join(HERE, 'workbuddy_checkin.py')
TOKEN_SCRIPT = os.path.join(HERE, 'trae_get_token.py')
CONFIG_DIR = paths.CONFIG_DIR
CONFIG_FILE = paths.trae_config_file()
WB_CONFIG_FILE = paths.workbuddy_config_file()
STATE_FILE = paths.trae_state_file()
WB_STATE_FILE = paths.workbuddy_state_file()
LOG_DIR = paths.LOG_DIR
VBS_LAUNCHER = os.path.join(HERE, '启动签到面板.vbs')

VENDORS = ('trae', 'workbuddy')
VENDOR_NAMES = {'trae': 'Trae', 'workbuddy': 'WorkBuddy'}
RESULT_JSON_PREFIX = '@@RESULT@@'

# 网页登录 / 换号引擎：缺文件时面板照常可用，只是对应按钮会提示
try:
    import trae_weblogin as WEB
except Exception:                                    # noqa: BLE001
    WEB = None
try:
    import trae_switch as SWITCH
except Exception:                                    # noqa: BLE001
    SWITCH = None
try:
    import trae_api as API
except Exception:                                    # noqa: BLE001
    API = None
try:
    import workbuddy_client as WB
except Exception:                                    # noqa: BLE001
    WB = None
try:
    import worktrae_webui as WEBUI
except Exception:                                    # noqa: BLE001
    WEBUI = None

APP_TITLE = 'WorkTrae'
APP_VERSION = 'v1.6.4'

BJ_TZ = timezone(timedelta(hours=8))   # 与 trae_checkin.py 的北京时间保持一致
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

# 默认签到时间：晚上 12:02（即次日 00:02，跨天第一个时间片，排队最少）
DEFAULT_SIGN_TIME = '00:02'
DEFAULT_SIGN_HHMM = (0, 2)

CONFIG_DEFAULTS = {
    'version': 1,
    'accounts': [],
    'device': {'keyPem': '', 'pubPem': '', 'machineId': '', 'deviceId': '',
               'name': '', 'model': '', 'brand': ''},
    'push': {'qywxToken': '', 'plusplusToken': ''},
    'schedule': {'time': DEFAULT_SIGN_TIME, 'retryEnabled': True, 'retryIntervalMin': 60,
                 'retryMax': 6, 'retryDeadline': '23:30', 'catchUp': True},
    'api': {'enabled': True, 'host': '127.0.0.1', 'port': 8791, 'token': '', 'password': ''},
    'webui': {'enabled': False, 'host': '127.0.0.1', 'port': 8792},
    'ui': {'theme': 'light', 'vendor': 'trae'},
    'lastAutoDate': '',
}

WORKBUDDY_CONFIG_DEFAULTS = {
    'version': 1,
    'accounts': [],
    'push': {'qywxToken': '', 'plusplusToken': ''},
    'schedule': {'time': DEFAULT_SIGN_TIME, 'retryEnabled': True, 'retryIntervalMin': 60,
                 'retryMax': 6, 'retryDeadline': '23:30', 'catchUp': True},
    'api': {'enabled': True, 'host': '127.0.0.1', 'port': 8791, 'token': '', 'password': ''},
    'webui': {'enabled': False, 'host': '127.0.0.1', 'port': 8792},
    'ui': {'theme': 'light', 'vendor': 'trae'},
    'lastAutoDate': '',
}

# 脚本最终会按 "图标 [状态] 名称：明细" 打印每个账号的结果
RESULT_RE = re.compile(
    r'^.*?\[(签到成功|已签到|待重试|失败|异常|未开放|鉴权失败)\]\s*(.+?)：\s*(.*)$')
BAD_STATUS = ('待重试', '失败', '异常', '未开放', '鉴权失败')

# 客户端真实设备号：旧版是 12~20 位数字，新版（TRAE SOLO CN 等）是 aha-<十六进制>
DEVICE_ID_RE = re.compile(r'^(?:\d{12,20}|aha-[0-9a-fA-F]{8,64})$')

STARTUP_DIR = os.path.join(
    os.environ.get('APPDATA', ''),
    'Microsoft', 'Windows', 'Start Menu', 'Programs', 'Startup')
STARTUP_LNK = os.path.join(STARTUP_DIR, 'Trae自动签到面板.lnk')


# ══════════════════════════════════════════════════════════════
# 通用小工具
# ══════════════════════════════════════════════════════════════
def bj_now():
    return datetime.now(BJ_TZ)


def today_str():
    return bj_now().strftime('%Y-%m-%d')


def parse_hhmm(text, default=None):
    """'8:00' / '08:00' -> (8, 0)；解析失败返回 default。"""
    text = str(text or '').strip().replace('：', ':')
    m = re.fullmatch(r'(\d{1,2}):(\d{2})', text)
    if not m:
        return default
    h, mi = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= mi <= 59:
        return h, mi
    return default


def read_json(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def mask_token(value):
    value = str(value or '')
    if len(value) <= 16:
        return value[:3] + '…' if value else ''
    return value[:10] + '…' + value[-6:]


def jwt_uid(token):
    """从 accessToken 里解出 uid（Trae 用 data.id，WorkBuddy 用 sub）。"""
    try:
        part = str(token or '').split('.')[1]
        part += '=' * (-len(part) % 4)
        data = json.loads(base64.urlsafe_b64decode(part))
        return str((data.get('data') or {}).get('id') or data.get('sub') or '')
    except Exception:
        return ''


def jwt_exp(token):
    """accessToken 的过期时间戳；解不出来返回 0。"""
    try:
        part = str(token or '').split('.')[1]
        part += '=' * (-len(part) % 4)
        data = json.loads(base64.urlsafe_b64decode(part))
        return int(data.get('exp') or 0)
    except Exception:
        return 0


def acct_key(acc):
    """Trae 用 uid > 名称；WorkBuddy 用 区域|uid（与 workbuddy_checkin.py 一致）。"""
    uid = str(acc.get('uid') or '').strip()
    if isinstance(acc, dict) and ('region' in acc or 'domain' in acc) and (
            'region' in acc or 'uin' in acc):
        region = acc.get('region') or ('global' if 'ai' in str(
            acc.get('domain') or '').lower() else 'cn')
        if uid:
            return '%s|%s' % (region, uid)
    return (uid
            or str(acc.get('name') or '').strip()
            or 'default')


def state_file_for(vendor='trae'):
    return WB_STATE_FILE if vendor == 'workbuddy' else STATE_FILE


def config_file_for(vendor='trae'):
    return WB_CONFIG_FILE if vendor == 'workbuddy' else CONFIG_FILE


def read_state(vendor='trae'):
    st = read_json(state_file_for(vendor), {}) or {}
    if st.get('date') != today_str():
        st = {'date': today_str(), 'done': {}, 'cooldown': {}}
    st.setdefault('done', {})
    st.setdefault('cooldown', {})
    return st


def cooldown_left(until_text):
    try:
        ts = time.mktime(time.strptime(str(until_text), '%Y-%m-%d %H:%M'))
    except Exception:
        return 0
    return max(0, int(ts - time.time()))


def text_get(widget):
    return widget.get('1.0', 'end-1c').strip()


def text_set(widget, value):
    widget.delete('1.0', 'end')
    widget.insert('1.0', value or '')


# ══════════════════════════════════════════════════════════════
# 开机自动启动
# ══════════════════════════════════════════════════════════════
def startup_enabled():
    return os.path.isfile(STARTUP_LNK)


def _ps_quote(value):
    """PowerShell 单引号字符串转义。"""
    return "'" + str(value).replace("'", "''") + "'"


def set_startup_enabled(enabled):
    """写入/删除「启动」文件夹里的快捷方式，返回 (是否成功, 提示)。"""
    if os.name != 'nt':
        return False, '开机自动启动仅支持 Windows'
    try:
        if not enabled:
            if os.path.isfile(STARTUP_LNK):
                os.remove(STARTUP_LNK)
            return True, '已关闭开机自动启动'
        if not os.path.isfile(VBS_LAUNCHER):
            return False, '找不到启动器：%s' % os.path.basename(VBS_LAUNCHER)
        os.makedirs(STARTUP_DIR, exist_ok=True)
        wscript = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'),
                               'System32', 'wscript.exe')
        script = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut(%s);"
            "$s.TargetPath=%s;$s.Arguments=%s;$s.WorkingDirectory=%s;"
            "$s.Description='WorkTrae 自动签到面板';$s.Save()"
        ) % (_ps_quote(STARTUP_LNK), _ps_quote(wscript),
             _ps_quote('"%s"' % VBS_LAUNCHER), _ps_quote(HERE))
        p = subprocess.run(
            ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script],
            capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
        if p.returncode != 0 or not os.path.isfile(STARTUP_LNK):
            err = p.stderr.decode('utf-8', 'replace').strip()[:200]
            return False, '创建开机启动快捷方式失败：%s' % (err or '未知原因')
        return True, '已开启开机自动启动（登录后自动打开面板）'
    except Exception as e:
        return False, '设置开机启动失败：%s' % e


# ══════════════════════════════════════════════════════════════
# 系统托盘（纯 ctypes，不引入 pystray / Pillow）
# ══════════════════════════════════════════════════════════════
class TrayIcon:
    """Windows 通知区图标：关闭窗口后程序留在后台，靠它回到前台。

    右键菜单：显示面板 / 立即签到 / 退出。所有回调都推到 msgq，
    由 Tk 主线程处理——Win32 消息线程绝不能直接碰控件。
    """

    WM_APP = 0x8000
    WM_TRAY = WM_APP + 20
    CMD_SHOW, CMD_RUN, CMD_EXIT = 1001, 1002, 1003

    def __init__(self, msgq, tooltip):
        self.ok = False
        self.msgq = msgq
        if os.name != 'nt':
            return
        try:
            import ctypes
            from ctypes import wintypes

            self._ct = ctypes
            self._wt = wintypes
            kernel32 = ctypes.windll.kernel32
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32
            self._user32 = user32

            LR = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                    wintypes.WPARAM, wintypes.LPARAM)

            class WNDCLASSW(ctypes.Structure):
                _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', LR),
                            ('cbClsExtra', ctypes.c_int), ('cbWndExtra', ctypes.c_int),
                            ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HICON),
                            ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                            ('lpszMenuName', wintypes.LPCWSTR),
                            ('lpszClassName', wintypes.LPCWSTR)]

            class NOTIFYICONDATAW(ctypes.Structure):
                _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND),
                            ('uID', wintypes.UINT), ('uFlags', wintypes.UINT),
                            ('uCallbackMessage', wintypes.UINT), ('hIcon', wintypes.HICON),
                            ('szTip', wintypes.WCHAR * 128), ('dwState', wintypes.DWORD),
                            ('dwStateMask', wintypes.DWORD), ('szInfo', wintypes.WCHAR * 256),
                            ('uVersion', wintypes.UINT), ('szInfoTitle', wintypes.WCHAR * 64),
                            ('dwInfoFlags', wintypes.DWORD)]

            self._NID = NOTIFYICONDATAW
            self._class_name = 'TraeCheckinTrayWnd'

            # 64 位下句柄必须按指针宽度传，否则 c_int 截断直接崩
            kernel32.GetModuleHandleW.restype = wintypes.HMODULE
            kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t
            user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT,
                                              wintypes.WPARAM, wintypes.LPARAM]
            user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
            user32.CreateWindowExW.restype = wintypes.HWND
            user32.CreateWindowExW.argtypes = [
                wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
            user32.LoadIconW.restype = wintypes.HICON
            user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
            user32.CreatePopupMenu.restype = wintypes.HMENU
            user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT,
                                           wintypes.WPARAM, wintypes.LPCWSTR]
            user32.TrackPopupMenu.restype = ctypes.c_int
            user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int,
                                              ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                              wintypes.LPVOID]
            user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            user32.DestroyMenu.argtypes = [wintypes.HMENU]
            user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT,
                                            wintypes.WPARAM, wintypes.LPARAM]
            user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND,
                                           wintypes.UINT, wintypes.UINT]
            user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD,
                                                  ctypes.POINTER(NOTIFYICONDATAW)]

            @LR
            def wndproc(hwnd, msg, wparam, lparam):
                try:
                    if msg == self._taskbar_msg:                # 资源管理器重启
                        self._add_icon()
                        return 0
                    if msg == self.WM_TRAY:
                        if lparam in (0x0202, 0x0203):          # 单击 / 双击 → 显示
                            self.msgq.put(('tray_show', None))
                        elif lparam == 0x0205:                  # 右键 → 菜单
                            self._popup(hwnd)
                        return 0
                    if msg == 0x0010:                           # WM_CLOSE
                        user32.DestroyWindow(hwnd)
                        return 0
                except Exception:
                    pass
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            self._wndproc = wndproc
            self._shell32 = shell32
            self._tooltip = tooltip[:120]
            # 资源管理器重启后托盘图标会消失，收到这个广播消息要重新挂上去
            user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterWindowMessageW.restype = wintypes.UINT
            self._taskbar_msg = user32.RegisterWindowMessageW('TaskbarCreated')
            hinst = kernel32.GetModuleHandleW(None)
            wc = WNDCLASSW()
            wc.lpfnWndProc = wndproc
            wc.hInstance = hinst
            wc.lpszClassName = self._class_name
            user32.RegisterClassW(ctypes.byref(wc))

            self.hwnd = user32.CreateWindowExW(
                0x08000000 | 0x80,        # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW：不进 Alt+Tab
                self._class_name, 'TraeTray', 0, 0, 0, 0, 0, None, None, hinst, None)
            if not self.hwnd:
                return
            if not self._add_icon():
                return
            threading.Thread(target=self._loop, daemon=True).start()
            self.ok = True
        except Exception:
            self.ok = False

    def _add_icon(self):
        ctypes = self._ct
        from ctypes import wintypes
        icon = self._user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(32512),
                                                      wintypes.LPCWSTR))
        nid = self._NID()
        nid.cbSize = ctypes.sizeof(self._NID)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = 0x1 | 0x2 | 0x4          # MESSAGE | ICON | TIP
        nid.uCallbackMessage = self.WM_TRAY
        nid.hIcon = icon
        nid.szTip = self._tooltip
        self._nid = nid
        return bool(self._shell32.Shell_NotifyIconW(0, ctypes.byref(nid)))

    def _popup(self, hwnd):
        ctypes = self._ct
        wintypes = self._wt
        user32 = self._user32
        menu = user32.CreatePopupMenu()
        for cmd, text in ((self.CMD_SHOW, '显示面板'), (self.CMD_RUN, '立即签到'),
                          (self.CMD_EXIT, '退出')):
            user32.AppendMenuW(menu, 0x0, cmd, text)
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(menu, 0x0100 | 0x0002, pt.x, pt.y, 0, hwnd, None)
        user32.DestroyMenu(menu)
        if cmd == self.CMD_SHOW:
            self.msgq.put(('tray_show', None))
        elif cmd == self.CMD_RUN:
            self.msgq.put(('tray_run', None))
        elif cmd == self.CMD_EXIT:
            self.msgq.put(('tray_exit', None))

    def _loop(self):
        ctypes = self._ct
        from ctypes import wintypes
        msg = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            self._user32.TranslateMessage(ctypes.byref(msg))
            self._user32.DispatchMessageW(ctypes.byref(msg))

    def destroy(self):
        if not self.ok:
            return
        try:
            self._ct.windll.shell32.Shell_NotifyIconW(2, self._ct.byref(self._nid))
            self._ct.windll.user32.PostMessageW(self.hwnd, 0x0010, 0, 0)
        except Exception:
            pass
        self.ok = False


_INSTANCE_MUTEX = []


def acquire_single_instance():
    """同一时间只允许一个面板在跑：常驻后台后重复双击启动只会开出一堆进程。"""
    if os.name != 'nt':
        return True
    try:
        k32 = ctypes.windll.kernel32
        handle = k32.CreateMutexW(None, True, 'Global\\TraeAutoCheckinPanel')
        already = k32.GetLastError() == 183      # ERROR_ALREADY_EXISTS
        _INSTANCE_MUTEX.append(handle)
        return not already
    except Exception:
        return True

# ══════════════════════════════════════════════════════════════
# 简单原生弹窗（ttk）
# ══════════════════════════════════════════════════════════════
class EntryBox:
    """给 ttk.Entry 包一层 .entry 属性，兼容旧代码里的 box.entry.configure(...)。"""

    def __init__(self, parent, variable, width=34, show=''):
        self.entry = ttk.Entry(parent, textvariable=variable, width=width, show=show)

    def pack(self, **kw):
        self.entry.pack(**kw)
        return self

    def grid(self, **kw):
        self.entry.grid(**kw)
        return self


class DialogBase(tk.Toplevel):
    def __init__(self, master, title):
        super().__init__(master)
        self.app = master
        self.result = None
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        self.container = ttk.Frame(self, padding=14)
        self.container.pack(fill='both', expand=True)

    def build_header(self, title, subtitle='', icon=None):
        ttk.Label(self.container, text=title, font=(UI_FONT, 11, 'bold')).pack(anchor='w')
        if subtitle:
            ttk.Label(self.container, text=subtitle, wraplength=620,
                      justify='left').pack(anchor='w', pady=(4, 0))

    def build_footer(self, buttons, top_pad=12):
        bar = ttk.Frame(self.container)
        bar.pack(fill='x', pady=(top_pad, 0))
        for item in reversed(buttons):
            text, command = item[0], item[1]
            ttk.Button(bar, text=text, command=command, width=10).pack(side='right', padx=(6, 0))
        return bar

    def add_form_row(self, parent, label, variable, hint='', show='', width=34, row=0):
        holder = ttk.Frame(parent)
        holder.pack(fill='x', pady=(6, 0))
        ttk.Label(holder, text=label).pack(anchor='w')
        box = EntryBox(holder, variable, width=width, show=show)
        box.pack(fill='x', pady=(2, 0))
        if hint:
            ttk.Label(holder, text=hint, style='Muted.TLabel').pack(anchor='w')
        return box

    def finish(self, master, focus_widget=None, modal=True):
        self.update_idletasks()
        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        x = master.winfo_rootx() + max(0, (master.winfo_width() - w) // 2)
        y = master.winfo_rooty() + max(0, (master.winfo_height() - h) // 3)
        self.geometry('+%d+%d' % (x, y))
        if modal:
            self.grab_set()
        if focus_widget is not None:
            try:
                focus_widget.focus_set()
            except Exception:
                pass


class PromptDialog(DialogBase):
    def __init__(self, master, title, prompt, initial='', hint='', ok_text='确定'):
        super().__init__(master, title)
        self.build_header(title, prompt)
        body = ttk.Frame(self.container)
        body.pack(fill='x', pady=(12, 0))
        self.var = tk.StringVar(value=str(initial or ''))
        self.box = EntryBox(body, self.var, width=42)
        self.box.pack(fill='x')
        if hint:
            ttk.Label(body, text=hint, style='Muted.TLabel', wraplength=460,
                      justify='left').pack(anchor='w', pady=(4, 0))
        self.build_footer([('取消', self._cancel), (ok_text, self._ok)])
        self.bind('<Return>', lambda e: self._ok())
        self.bind('<Escape>', lambda e: self._cancel())
        self.protocol('WM_DELETE_WINDOW', self._cancel)
        self.finish(master, self.box.entry)
        self.wait_window(self)

    def _ok(self):
        self.result = self.var.get().strip()
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    @classmethod
    def ask(cls, master, title, prompt, initial='', hint='', ok_text='确定'):
        dlg = cls(master, title, prompt, initial, hint, ok_text)
        return dlg.result


class AccountDialog(DialogBase):
    fields = (
        ('name', '备注名称', ''),
        ('uid', 'UID', ''),
        ('refreshToken', 'refreshToken', ''),
        ('accessToken', 'accessToken（可留空）', ''),
        ('deviceId', '设备号（可留空）', ''),
    )

    def __init__(self, master, account=None, default_name=''):
        super().__init__(master, '编辑账号' if account else '添加账号')
        self._raw = dict(account or {})
        self._default_name = default_name
        self.build_header(
            '编辑 Trae 账号' if account else '添加 Trae 账号',
            '小号只填 refreshToken 即可。不知道去哪拿？先登录 Trae 客户端，再点面板上的「读取本机账号」。')
        form = ttk.Frame(self.container)
        form.pack(fill='x', pady=(10, 0))
        self.vars = {}
        self.boxes = {}
        for row, (key, label, hint) in enumerate(self.fields):
            if key == 'deviceId':
                value = str(self._raw.get('realDeviceId') or self._raw.get('deviceId') or '')
            else:
                value = str(self._raw.get(key) or '')
            var = tk.StringVar(value=value)
            show = '*' if key in ('refreshToken', 'accessToken') else ''
            self.vars[key] = var
            self.boxes[key] = self.add_form_row(form, label, var, hint, show=show,
                                                width=34, row=row)

        show_row = ttk.Frame(self.container)
        show_row.pack(fill='x', pady=(8, 0))
        self.var_show = tk.BooleanVar(value=False)
        ttk.Checkbutton(show_row, text='显示凭据', variable=self.var_show,
                        command=self._toggle_show).pack(side='left')

        bind = ttk.Frame(self.container)
        bind.pack(fill='x', pady=(8, 0))
        ttk.Label(bind, text='绑定客户端').pack(side='left')
        clients = ['自动'] + (SWITCH.known_clients() if SWITCH else [])
        self.var_client = tk.StringVar(value=str(self._raw.get('client') or '自动'))
        ttk.Combobox(bind, textvariable=self.var_client, values=clients, width=15,
                     state='readonly').pack(side='left', padx=(6, 6))
        ttk.Button(bind, text='读取该号设备密钥', command=self._read_local_keys).pack(side='left')
        self.var_bind_hint = tk.StringVar(
            value='已带密钥' if self._raw.get('deviceKeyPem') else '缺密钥，可点左侧按钮补齐')
        ttk.Label(bind, textvariable=self.var_bind_hint,
                  style='Muted.TLabel').pack(side='left', padx=(8, 0))

        ttk.Label(self.container,
                  text='提示：同一台电脑上的真实设备号一天只能签一个账号；'
                       '多账号请分别登录各自客户端后「读取本机账号」。',
                  style='Muted.TLabel', wraplength=620,
                  justify='left').pack(anchor='w', pady=(10, 0))

        self.build_footer([('取消', self.destroy), ('保存', self._on_ok)])
        self.bind('<Return>', lambda e: self._on_ok())
        self.bind('<Escape>', lambda e: self.destroy())
        self.finish(master, self.boxes['refreshToken'].entry)
        self.wait_window(self)

    def _toggle_show(self):
        show = '' if self.var_show.get() else '*'
        for key in ('refreshToken', 'accessToken'):
            self.boxes[key].entry.configure(show=show)

    def _read_local_keys(self):
        """按 uid / 设备号在绑定的客户端里找回这套设备密钥。"""
        if SWITCH is None:
            self.var_bind_hint.set('缺少 trae_switch.py')
            return
        client = '' if self.var_client.get() == '自动' else self.var_client.get()
        info = SWITCH.bind_info({'uid': self.vars['uid'].get().strip(),
                                 'realDeviceId': self.vars['deviceId'].get().strip(),
                                 'client': client})
        if not info.get('privateKeyPem'):
            self.var_bind_hint.set('该客户端里没有可用密钥')
            return
        self._raw['deviceKeyPem'] = info['privateKeyPem']
        self._raw['devicePubPem'] = info['publicKeyPem']
        if info.get('machineId'):
            self._raw['machineId'] = info['machineId']
        if info.get('deviceId'):
            self.vars['deviceId'].set(info['deviceId'])
        self.var_bind_hint.set('已读取：%s' % info['deviceId'])

    def _on_ok(self):
        vals = {k: v.get().strip() for k, v in self.vars.items()}
        if not vals['refreshToken'] and not vals['accessToken']:
            messagebox.showwarning('缺少凭据', 'refreshToken 和 accessToken 至少要填一个。', parent=self)
            return
        if vals['refreshToken'].startswith('eyJ'):
            if not messagebox.askyesno(
                    '确认凭据类型',
                    'refreshToken 看起来像 accessToken（eyJ 开头）。\n'
                    '两者填反会导致「鉴权失败」，仍然保存吗？', parent=self):
                return
        if vals['accessToken'] and not vals['accessToken'].startswith('eyJ'):
            if not messagebox.askyesno(
                    '确认凭据类型',
                    'accessToken 通常以 eyJ 开头，当前值可能不是 accessToken。\n仍然保存吗？',
                    parent=self):
                return
        did = vals['deviceId']
        if did and not DEVICE_ID_RE.match(did):
            messagebox.showwarning(
                '设备号格式不对',
                '设备号应是客户端注册的标识：12~20 位数字，或 aha- 开头的十六进制。\n'
                '不确定就留空，让面板自动读取真实设备号。', parent=self)
            return

        acc = dict(self._raw)
        old_did = str(acc.get('realDeviceId') or acc.get('deviceId') or '')
        client = self.var_client.get().strip()
        if client and client != '自动':
            acc['client'] = client
        else:
            acc.pop('client', None)
        acc['name'] = vals['name'] or self._default_name
        acc['uid'] = vals['uid']
        acc['refreshToken'] = vals['refreshToken']
        acc['accessToken'] = vals['accessToken']
        if did != old_did:
            acc['realDeviceId'] = did
            acc.pop('deviceId', None)
        if not acc.get('uid') and acc.get('accessToken'):
            acc['uid'] = jwt_uid(acc['accessToken'])
        for key in ('uid', 'accessToken', 'refreshToken', 'realDeviceId'):
            if not str(acc.get(key) or '').strip():
                acc.pop(key, None)
        acc['enabled'] = bool(acc.get('enabled', True))
        self.result = acc
        self.destroy()


class AddAccountDialog(DialogBase):
    """两个入口：手动填凭据，或直接打开浏览器授权登录后自动入库。"""

    def __init__(self, master):
        super().__init__(master, '添加账号')
        self.build_header(
            '选择添加方式',
            '从浏览器获取：打开官网授权页，用手机号 + 验证码登录，成功后自动入库。\n'
            '手动填写：粘贴别处导出的 refreshToken。')
        row = ttk.Frame(self.container)
        row.pack(fill='x', pady=(14, 0))
        ttk.Button(row, text='从浏览器获取', command=lambda: self._pick('web')).pack(side='left')
        ttk.Button(row, text='手动填写', command=lambda: self._pick('manual')).pack(side='left', padx=(8, 0))
        self.build_footer([('取消', self.destroy)])
        self.bind('<Escape>', lambda e: self.destroy())
        self.finish(master)
        self.wait_window(self)

    def _pick(self, value):
        self.result = value
        self.destroy()


class WorkBuddyAccountDialog(DialogBase):
    """WorkBuddy 账号手动编辑：支持国内版 / 国际版，可只填 accessToken 或 refreshToken。"""

    REGIONS = (('国内版（WorkBuddy）', 'cn', 'www.workbuddy.cn'),
               ('国际版（WorkBuddy AI）', 'global', 'www.workbuddy.ai'))

    def __init__(self, master, account=None, default_name=''):
        super().__init__(master, '编辑 WorkBuddy 账号' if account else '添加 WorkBuddy 账号')
        self._raw = dict(account or {})
        self.build_header(
            '编辑 WorkBuddy 账号' if account else '添加 WorkBuddy 账号',
            '请选择账号所属版本（国内版 / 国际版分别对应各自的客户端与登录态）；'
            '不知道 token 就先登录客户端，再点「读取本机账号」自动解密导入。')
        form = ttk.Frame(self.container)
        form.pack(fill='x', pady=(10, 0))
        self.vars = {}
        self.boxes = {}
        self._form = form

        def add_row(key, label, hint, value='', show=''):
            var = tk.StringVar(value=str(value or ''))
            box = self.add_form_row(form, label, var, hint, show=show, width=34, row=0)
            self.vars[key] = var
            self.boxes[key] = box

        add_row('name', '备注名称', '', self._raw.get('name') or default_name)
        add_row('uid', 'UID', '', self._raw.get('uid') or '')
        add_row('uin', 'UIN', '', self._raw.get('uin') or '')

        region = self._raw.get('region')
        if region not in ('cn', 'global'):
            region = 'global' if 'ai' in str(self._raw.get('domain') or '').lower() else 'cn'
        region_box = ttk.Frame(form)
        region_box.pack(fill='x', pady=(6, 0))
        ttk.Label(region_box, text='版本').pack(anchor='w')
        self.var_region = tk.StringVar(
            value=self.REGIONS[1][0] if region == 'global' else self.REGIONS[0][0])
        combo = ttk.Combobox(region_box, textvariable=self.var_region, state='readonly', width=30,
                             values=[item[0] for item in self.REGIONS])
        combo.pack(anchor='w', pady=(2, 0))
        combo.bind('<<ComboboxSelected>>', self._on_region)
        add_row('domain', '登录域', '',
                self._raw.get('domain') or ('www.workbuddy.ai' if region == 'global'
                                            else 'www.workbuddy.cn'))
        add_row('accessToken', 'accessToken', '', self._raw.get('accessToken') or '', '*')
        add_row('refreshToken', 'refreshToken', '', self._raw.get('refreshToken') or '', '*')

        show_row = ttk.Frame(self.container)
        show_row.pack(fill='x', pady=(8, 0))
        self.var_show = tk.BooleanVar(value=False)
        ttk.Checkbutton(show_row, text='显示凭据', variable=self.var_show,
                        command=self._toggle_show).pack(side='left')

        ttk.Label(self.container,
                  text='提示：切换客户端账号会重启对应版本客户端，但不会动聊天记录。',
                  style='Muted.TLabel', wraplength=560,
                  justify='left').pack(anchor='w', pady=(8, 0))

        self.build_footer([('取消', self.destroy), ('保存', self._on_ok)])
        self.bind('<Return>', lambda e: self._on_ok())
        self.bind('<Escape>', lambda e: self.destroy())
        self.finish(master)
        self.wait_window(self)

    def _current_region(self):
        label = self.var_region.get()
        for name, region, _domain in self.REGIONS:
            if name == label:
                return region
        return 'cn'

    def _on_region(self, _event=None):
        region = self._current_region()
        default = 'www.workbuddy.ai' if region == 'global' else 'www.workbuddy.cn'
        cur = self.vars['domain'].get().strip()
        if not cur or cur in ('www.workbuddy.ai', 'www.workbuddy.cn',
                              'www.codebuddy.ai', 'www.codebuddy.cn'):
            self.vars['domain'].set(default)

    def _toggle_show(self):
        show = '' if self.var_show.get() else '*'
        for key in ('accessToken', 'refreshToken'):
            self.boxes[key].entry.configure(show=show)

    def _on_ok(self):
        vals = {k: v.get().strip() for k, v in self.vars.items()}
        if not vals['accessToken'] and not vals['refreshToken']:
            messagebox.showwarning('缺少凭据', 'accessToken 和 refreshToken 至少要填一个。', parent=self)
            return
        region = self._current_region()
        domain = vals['domain'] or ('www.workbuddy.ai' if region == 'global' else 'www.workbuddy.cn')
        uid = vals['uid'] or jwt_uid(vals['accessToken'])
        if not uid:
            seed = (vals['refreshToken'] or vals['accessToken']).encode('utf-8')
            uid = 'wb-' + hashlib.sha1(seed).hexdigest()[:12]
        name = vals['name'] or str(self._raw.get('name') or self._raw.get('nickname') or uid)
        expires = 0
        if vals['accessToken']:
            try:
                expires = int(jwt_exp(vals['accessToken'])) * 1000
            except Exception:
                expires = 0
        acc = dict(self._raw)
        acc.update({
            'uid': uid,
            'uin': vals['uin'],
            'name': name,
            'nickname': str(acc.get('nickname') or name),
            'region': region,
            'domain': domain,
            'accessToken': vals['accessToken'],
            'refreshToken': vals['refreshToken'],
            'expiresAt': expires or int(acc.get('expiresAt') or 0),
            'enabled': bool(acc.get('enabled', True)),
        })
        meta = dict(acc.get('accountMeta') or {})
        meta.update({'uid': uid, 'uin': vals['uin'] or meta.get('uin', ''),
                     'nickname': acc['nickname']})
        acc['accountMeta'] = meta
        auth = dict(acc.get('authMeta') or {})
        auth.update({'accessToken': acc['accessToken'], 'refreshToken': acc['refreshToken'],
                     'expiresAt': acc['expiresAt'], 'domain': domain, 'tokenType': 'Bearer'})
        acc['authMeta'] = auth
        if not acc.get('encryptedFields'):
            acc['encryptedFields'] = list(getattr(
                WB, 'DEFAULT_ENCRYPTED_PATHS',
                ('account.nickname', 'auth.accessToken', 'auth.refreshToken')))
        self.result = acc
        self.destroy()


class WorkBuddyAddDialog(DialogBase):
    """WorkBuddy 添加账号入口：本机读取 / 国内浏览器授权 / 国际浏览器授权 / 手动填写。"""

    def __init__(self, master):
        super().__init__(master, '添加 WorkBuddy 账号')
        self.build_header(
            '选择添加方式',
            '读取本机账号：自动解密国内版 / 国际版客户端登录态（推荐）。\n'
            '浏览器授权：不用开客户端；手动填写：粘贴别处导出的 token。')
        grid = ttk.Frame(self.container)
        grid.pack(fill='x', pady=(12, 0))
        tiles = (
            ('读取本机账号', 'local'),
            ('手动填写', 'manual'),
            ('浏览器授权 · 国内版', 'web_cn'),
            ('浏览器授权 · 国际版', 'web_global'),
        )
        for idx, (text, value) in enumerate(tiles):
            ttk.Button(grid, text=text, command=lambda v=value: self._pick(v)).grid(
                row=idx // 2, column=idx % 2, sticky='we', padx=4, pady=4)
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)
        self.build_footer([('取消', self.destroy)])
        self.bind('<Escape>', lambda e: self.destroy())
        self.finish(master)
        self.wait_window(self)

    def _pick(self, value):
        self.result = value
        self.destroy()


class WebAuthDialog(DialogBase):
    """等浏览器授权时的进度窗：授权成功/失败/取消都会立刻关掉它。"""

    def __init__(self, master, on_cancel=None, on_reopen=None, product='Trae'):
        super().__init__(master, '正在授权')
        self._on_cancel = on_cancel
        self._on_reopen = on_reopen
        self._job = None
        self._start = time.time()
        if product == 'WorkBuddy':
            hint = ('已打开 WorkBuddy 授权页：按页面提示完成登录。\n'
                    '检测到授权完成后，本窗口会自动关闭并把账号加进列表。')
        else:
            hint = ('已打开 Trae 官网授权页：输入手机号 → 获取验证码 → 登录。\n'
                    '检测到授权完成后，本窗口会自动关闭并把账号加进列表。')
        self.build_header('请在浏览器里完成登录', hint)

        self.var_status = tk.StringVar(value='等待授权…')
        self.lab_status = ttk.Label(self.container, textvariable=self.var_status,
                                    font=(UI_FONT, 10, 'bold'))
        self.lab_status.pack(anchor='w', pady=(14, 0))

        self.var_elapsed = tk.StringVar(value='已等待 0 秒')
        ttk.Label(self.container, textvariable=self.var_elapsed,
                  style='Muted.TLabel').pack(anchor='w', pady=(2, 0))

        bar = ttk.Frame(self.container)
        bar.pack(fill='x', pady=(12, 0))
        ttk.Button(bar, text='重新打开浏览器', command=self._reopen).pack(side='left')
        ttk.Button(bar, text='取消授权', command=self._cancel).pack(side='right')

        self.protocol('WM_DELETE_WINDOW', self._cancel)
        self.finish(master, modal=False)
        self.lift()
        self._tick()

    def _tick(self):
        if not self.winfo_exists():
            return
        self.var_elapsed.set('已等待 %d 秒' % int(time.time() - self._start))
        self._job = self.after(200, self._tick)

    def set_status(self, text, level='accent'):
        if not self.winfo_exists():
            return
        self.var_status.set(text)

    def _reopen(self):
        if self._on_reopen:
            try:
                self._on_reopen()
            except Exception:                                # noqa: BLE001
                pass

    def _cancel(self):
        self.set_status('正在取消…', 'warn')
        if self._on_cancel:
            try:
                self._on_cancel()
            except Exception:                                # noqa: BLE001
                pass

    def close(self):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:                                # noqa: BLE001
                pass
            self._job = None
        if self.winfo_exists():
            self.destroy()


class WebUserDialog(DialogBase):
    """桌面面板里添加 / 编辑 WebUI 用户。"""

    ROLES = (('管理员', 'admin'), ('操作员', 'operator'), ('只读', 'viewer'))

    def __init__(self, master, user=None):
        super().__init__(master, '编辑 WebUI 用户' if user else '添加 WebUI 用户')
        self._user = dict(user or {})
        self._editing = bool(user)
        self.build_header(
            '编辑 WebUI 用户' if self._editing else '添加 WebUI 用户',
            '管理员可管理全部功能；操作员可触发签到与修改定时；只读只能查看。')
        form = ttk.Frame(self.container)
        form.pack(fill='x', pady=(10, 0))

        self.var_username = tk.StringVar(value=str(self._user.get('username') or ''))
        self.var_display = tk.StringVar(value=str(self._user.get('displayName') or ''))
        self.var_password = tk.StringVar(value='')
        role_label = '只读'
        for label, value in self.ROLES:
            if value == (self._user.get('role') or 'viewer'):
                role_label = label
        self.var_role = tk.StringVar(value=role_label)
        self.var_enabled = tk.BooleanVar(value=bool(self._user.get('enabled', True)))
        self._password_entry = None

        self.box_username = self.add_form_row(form, '用户名（3~32 位字母 / 数字 / _ . -）',
                                              self.var_username, width=32)
        if self._editing:
            self.box_username.entry.configure(state='readonly')
        self.box_display = self.add_form_row(form, '显示名（可选）', self.var_display, width=32)

        role_box = ttk.Frame(form)
        role_box.pack(fill='x', pady=(6, 0))
        ttk.Label(role_box, text='角色').pack(anchor='w')
        ttk.Combobox(role_box, textvariable=self.var_role, state='readonly', width=29,
                     values=[label for label, _value in self.ROLES]).pack(anchor='w', pady=(2, 0))

        label = '新密码（留空则不修改）' if self._editing else '密码（至少 8 位）'
        self.box_password = self.add_form_row(form, label, self.var_password, width=32, show='*')

        if self._editing:
            ttk.Checkbutton(form, text='启用该用户', variable=self.var_enabled).pack(
                anchor='w', pady=(8, 0))

        self.build_footer([('取消', self.destroy), ('保存', self._on_ok)])
        self.bind('<Return>', lambda e: self._on_ok())
        self.bind('<Escape>', lambda e: self.destroy())
        self.finish(master, self.box_username.entry if not self._editing
                    else self.box_display.entry)
        self.wait_window(self)

    def _role_value(self):
        label = self.var_role.get()
        for text, value in self.ROLES:
            if text == label:
                return value
        return 'viewer'

    def _on_ok(self):
        username = self.var_username.get().strip()
        password = self.var_password.get()
        if not self._editing and not username:
            messagebox.showwarning('添加用户', '请输入用户名。', parent=self)
            return
        if not self._editing and len(password) < 8:
            messagebox.showwarning('添加用户', '密码至少 8 位。', parent=self)
            return
        if self._editing and password and len(password) < 8:
            messagebox.showwarning('编辑用户', '新密码至少 8 位，或留空保持不变。', parent=self)
            return
        self.result = {
            'username': username,
            'displayName': self.var_display.get().strip(),
            'password': password,
            'role': self._role_value(),
            'enabled': bool(self.var_enabled.get()),
        }
        self.destroy()


class AccountList(ttk.Frame):
    """账号列表：ttk.Treeview 实现，接口与旧的自绘列表保持一致。"""

    def __init__(self, parent, app, on_activate=None, on_context=None):
        super().__init__(parent)
        self.app = app
        self.on_activate = on_activate
        self.on_context = on_context
        self._empty = ('还没有账号', '')
        self._rows_by_key = {}
        self.tree = ttk.Treeview(self, columns=('name', 'status', 'credits', 'info'),
                                 show='headings', selectmode='browse', height=5)
        for cid, text, width, anchor in (
                ('name', '名称', 170, 'w'), ('status', '状态', 90, 'center'),
                ('credits', '积分', 100, 'e'), ('info', '信息', 520, 'w')):
            self.tree.heading(cid, text=text)
            self.tree.column(cid, width=width, anchor=anchor, stretch=(cid == 'info'))
        vsb = ttk.Scrollbar(self, orient='vertical', command=self.tree.yview)
        hsb = ttk.Scrollbar(self, orient='horizontal', command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')
        hsb.pack(side='bottom', fill='x')
        self.empty_label = ttk.Label(self, text='', style='Muted.TLabel')
        self.tree.bind('<Double-1>', self._on_double)
        self.tree.bind('<Button-3>', self._on_right)
        self.tree.bind('<Return>', lambda e: self._activate())
        self.refresh_theme(app.t)

    def refresh_theme(self, t):
        try:
            self.tree.tag_configure('disabled', foreground=t['muted'])
        except tk.TclError:
            pass

    def set_rows(self, rows, empty=None):
        if empty is not None:
            self._empty = empty
        selected = self.get_selected()
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        self._rows_by_key = {}
        for row in rows or []:
            key = str(row.get('key'))
            self._rows_by_key[key] = row
            name = str(row.get('name') or '')
            if row.get('group'):
                name = '%s ｜ %s' % (row.get('group'), name)
            tags = []
            if row.get('disabled'):
                tags.append('disabled')
            self.tree.insert('', 'end', iid=key, values=(
                name, str(row.get('status') or ''), str(row.get('credits') or ''),
                str(row.get('sub') or '')), tags=tuple(tags))
        if selected and selected in self._rows_by_key:
            self.select_key(selected)
        self._draw_empty()

    def _draw_empty(self):
        if self._rows_by_key:
            self.empty_label.place_forget()
            return
        title, sub = self._empty if isinstance(self._empty, tuple) else (str(self._empty), '')
        self.empty_label.configure(text=title + ('\n' + sub if sub else ''))
        self.empty_label.place(relx=0.5, rely=0.4, anchor='center')

    def get_selected(self):
        sel = self.tree.selection()
        return sel[0] if sel else None

    def select_key(self, key):
        key = str(key)
        if key in self._rows_by_key:
            self.tree.selection_set(key)
            self.tree.focus(key)
            self.tree.see(key)
            return True
        return False

    def _activate(self):
        key = self.get_selected()
        if key and self.on_activate:
            self.on_activate(key)

    def _on_double(self, _event=None):
        self._activate()

    def _on_right(self, event):
        key = self.tree.identify_row(event.y)
        if not key:
            return
        self.tree.selection_set(key)
        self.tree.focus(key)
        if self.on_context:
            self.on_context(event, key)


class RegionFilter(ttk.Combobox):
    """WorkBuddy 国内版 / 国际版筛选，保留旧接口的 .value 属性。"""

    LABELS = (('all', '全部版本'), ('cn', '国内版'), ('global', '国际版'))

    def __init__(self, parent, command=None):
        super().__init__(parent, state='readonly', width=10,
                         values=[label for _key, label in self.LABELS])
        self._command = command
        self.set(self.LABELS[0][1])
        self.bind('<<ComboboxSelected>>', self._changed)

    @property
    def value(self):
        label = self.get()
        for key, text in self.LABELS:
            if text == label:
                return key
        return 'all'

    def set_value(self, value):
        for key, text in self.LABELS:
            if key == value:
                self.set(text)
                return
        self.set(self.LABELS[0][1])

    def _changed(self, _event=None):
        if self._command is not None:
            self._command()

# ══════════════════════════════════════════════════════════════
# 主界面
# ══════════════════════════════════════════════════════════════
class App(tk.Tk):
    def __init__(self, selftest=False):
        super().__init__()
        self.selftest = selftest
        self.cfgs = {vendor: self._read_config(vendor) for vendor in VENDORS}
        saved_vendor = str((self.cfgs['trae'].get('ui') or {}).get('vendor')
                           or (self.cfgs['workbuddy'].get('ui') or {}).get('vendor') or 'trae')
        self.vendor = saved_vendor if saved_vendor in VENDORS else 'trae'
        self.cfg = self.cfgs[self.vendor]
        self.theme_name = str((self.cfg.get('ui') or {}).get('theme')
                              or (self.cfgs['trae'].get('ui') or {}).get('theme') or 'light')
        if self.theme_name not in THEMES:
            self.theme_name = 'light'
        self.t = THEMES[self.theme_name]

        self.running = False
        self.extracting = False
        self.web_running = False
        self.web_stop = threading.Event()
        self.web_dialog = None
        self._web_url = ''
        self.switching = False
        self.msgq = queue.Queue()
        self.retry_state = {vendor: {'at': None, 'count': 0, 'date': today_str()}
                            for vendor in VENDORS}
        self._run_interactive = False
        self._run_vendor = None
        self._pending_run = None
        self._auto_fail_at = {vendor: None for vendor in VENDORS}
        self._catchup_pending = {vendor: False for vendor in VENDORS}
        self._credits_pending = False
        self._startup_catchup_done = False
        self._startup_catchup_tries = 0
        self.tray = None
        self._hidden_once = False
        # 端口接口：托盘常驻时给 AstrBot 之类的机器人用
        self.api_server = None
        self.api_events = (API.EventLog(os.path.join(LOG_DIR, 'api_events.jsonl'))
                           if API else None)
        self._api_lock = threading.Lock()
        self._api_snapshot = {}
        self._last_run_summary = {vendor: {} for vendor in VENDORS}
        # WebUI：浏览器管理面板（独立端口、多用户、IP 风控）
        self.webui_server = None
        self.webui_auth = None
        self._webui_lock = threading.Lock()
        self._webui_last_error = ''
        self._webui_users = {}

        self.title('%s %s' % (APP_TITLE, APP_VERSION))
        self._apply_initial_geometry()
        self.configure(bg=self.t['bg'])
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self.report_callback_exception = self._on_tk_error

        self._init_style()
        self._build_header()
        self._build_action_bar()
        self._build_footer()
        self._build_tabs()
        self._apply_config_to_widgets()
        self._apply_vendor_view()
        self.apply_theme(self.theme_name, save=False)
        self._write_config_files()
        for _vendor in VENDORS:
            try:
                self._sync_tokens_from_cache(_vendor)
            except Exception:
                pass

        self.bind('<Control-s>', lambda e: self.save_config())
        self.bind('<F5>', lambda e: self.start_run('手动'))

        self.log_ui('面板已启动，配置目录：%s' % CONFIG_DIR, 'dim')
        self.refresh_status()
        self.refresh_live_account()
        if self.vendor == 'trae':
            self.after(300, self._auto_bind_accounts)
        self.after(1500, self._refresh_credits)
        self.after(120, self._pump)
        self.after(1000, self._tick)
        if not selftest:
            self._init_tray()
            self._init_api()
            self._init_webui()
            # 停机期间错过了签到：打开面板就补上，不必等到第二天
            self.after(3500, self._startup_catchup)
            if not self.cfg.get('accounts'):
                self.after(900, lambda: self.extract_accounts(auto=True))
            elif self.vendor == 'trae' and self._needs_device_sync():
                self.after(1200, lambda: self.extract_accounts(auto=True))

    def _apply_initial_geometry(self):
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        except Exception:
            sw, sh = 1280, 800
        width = max(560, min(1120, sw - 60))
        height = max(460, min(800, sh - 90))
        x = max(0, (sw - width) // 2)
        y = max(0, (sh - height) // 3)
        self.geometry('%dx%d+%d+%d' % (width, height, x, y))
        # 允许缩到 560×420：再小就该上滚动条了
        self.minsize(560, 420)

    # ---------- 托盘 ----------
    def _init_tray(self):
        try:
            self.tray = TrayIcon(self.msgq, '%s · 后台运行中' % APP_TITLE)
            if self.tray.ok:
                self.log_ui('关闭窗口后会留在后台（托盘图标可恢复 / 退出）', 'dim')
            else:
                self.tray = None
        except Exception:
            self.tray = None

    def _show_window(self):
        try:
            self.deiconify()
            self.state('normal')
            self.lift()
            self.focus_force()
        except Exception:
            pass
        self._hidden_once = False

    def _hide_to_tray(self):
        self.withdraw()
        if not self._hidden_once:
            self._hidden_once = True
            self.log_ui('已最小化到托盘，签到仍按计划执行', 'dim')

    # ---------- 端口接口（AstrBot 等外部程序用） ----------
    def _init_api(self):
        if API is None or self.api_events is None:
            self.log_ui('trae_api.py 缺失，端口接口不可用', 'warn')
            return
        conf = self.cfg.get('api') or {}
        if not bool(conf.get('enabled', True)):
            self.log_ui('端口接口已在配置里关闭', 'dim')
            return
        self._refresh_api_snapshot()
        try:
            server = API.TraeApiServer(self, conf.get('host') or API.DEFAULT_HOST,
                                       conf.get('port') or API.DEFAULT_PORT,
                                       conf.get('token') or '', self.api_events,
                                       password=conf.get('password') or '')
            if server.start():
                self.api_server = server
                mode = '，AES-256-GCM 加密通讯已开启' if server.password else ''
                self.log_ui('接口已启动：http://%s:%d（AstrBot 插件连这个端口%s）'
                            % (server.host, server.port, mode), 'ok')
            else:
                self.log_ui('接口端口 %s 被占用，AstrBot 插件会连不上'
                            % (conf.get('port') or API.DEFAULT_PORT), 'warn')
        except Exception as e:                          # noqa: BLE001
            self.log_ui('接口启动失败：%s' % e, 'err')

    def _stop_api(self):
        server = self.api_server
        self.api_server = None
        if server is not None:
            try:
                server.stop()
            except Exception:                           # noqa: BLE001
                pass

    def _restart_api(self):
        self._stop_api()
        self._init_api()

    # ---------- WebUI 面板 ----------
    def _init_webui(self):
        if WEBUI is None:
            self._webui_last_error = '缺少 worktrae_webui.py'
            self.log_ui('worktrae_webui.py 缺失，WebUI 面板不可用', 'warn')
            self._update_webui_status_label()
            return
        conf = self.cfg.get('webui') or {}
        if not bool(conf.get('enabled', False)):
            self._webui_last_error = ''
            self._update_webui_status_label()
            return
        if self.webui_server is not None:
            self._update_webui_status_label()
            return
        self._webui_last_error = ''
        try:
            if self.webui_auth is None:
                self.webui_auth = WEBUI.AuthStore(paths.webui_auth_file())
            code = self.webui_auth.ensure_setup_code()
            server = WEBUI.WorkTraeWebUIServer(
                self, self.webui_auth,
                conf.get('host') or WEBUI.DEFAULT_HOST,
                conf.get('port') or WEBUI.DEFAULT_PORT,
                static_dir=WEBUI.default_static_dir(),
                on_log=lambda msg, level='info': self.msgq.put(('log', msg)))
            if server.start():
                self.webui_server = server
                self.log_ui('WebUI 已启动：http://%s:%d（浏览器访问，多用户 / 权限 / IP 风控）'
                            % (server.host, server.port), 'ok')
                if code:
                    self.log_ui('WebUI 首次使用需要创建管理员：请到「WebUI」页签查看一次性初始化码', 'head')
            else:
                self._webui_last_error = '端口 %s 被占用或无法监听' % (
                    conf.get('port') or WEBUI.DEFAULT_PORT)
                self.log_ui('WebUI %s，WebUI 未启动' % self._webui_last_error, 'warn')
        except Exception as e:                          # noqa: BLE001
            self._webui_last_error = str(e)
            self.log_ui('WebUI 启动失败：%s' % e, 'err')
        self._update_webui_status_label()
        self._refresh_webui_users()

    def _stop_webui(self):
        server = self.webui_server
        self.webui_server = None
        if server is not None:
            try:
                server.stop()
            except Exception:                           # noqa: BLE001
                pass

    def _restart_webui(self):
        self._stop_webui()
        self._init_webui()
        self._update_webui_status_label()

    def _update_webui_status_label(self):
        if not hasattr(self, 'var_webui_status'):
            return
        try:
            server = self.webui_server
            conf = self.cfg.get('webui') or {}
            code = ''
            if self.webui_auth is not None:
                try:
                    code = self.webui_auth.setup_code()
                except Exception:
                    code = ''
            if server is None:
                if bool(conf.get('enabled', False)):
                    text = 'WebUI 已启用但未在运行'
                    if self._webui_last_error:
                        text += '：%s' % self._webui_last_error
                    else:
                        text += '（点「保存并应用」重试）'
                else:
                    text = 'WebUI 未启用'
            else:
                text = '运行中：http://%s:%d' % (server.host, server.port)
                if server.host in ('0.0.0.0', '::'):
                    text += '（本机 http://127.0.0.1:%d）' % server.port
            self.var_webui_status.set(text)
            if hasattr(self, 'var_webui_setup'):
                hint = '监听地址 0.0.0.0 允许局域网访问，127.0.0.1 仅本机。'
                if self.webui_auth is not None and self.webui_auth.initialized():
                    self.var_webui_setup.set(
                        '管理员已初始化，可在下方或浏览器 WebUI 里管理用户。' + hint)
                elif code:
                    self.var_webui_setup.set(
                        '一次性初始化码：%s（仅在面板显示、不写入日志；在浏览器里创建管理员）。' % code + hint)
                else:
                    self.var_webui_setup.set(
                        '启用 WebUI 后会生成一次性初始化码（10 位字母数字，显示在这里）。' + hint)
        except Exception:                               # noqa: BLE001
            pass

    # ---------- WebUI 后端适配（HTTP 线程调用，不直接碰 Tk） ----------
    @staticmethod
    def _int_or(value, default):
        try:
            return int(value)
        except (TypeError, ValueError):
            return default

    def _shared_config_from_disk(self):
        """HTTP 线程安全地读取共享配置：优先磁盘（原子写入），失败退回内存。"""
        disk = secure_store.load_config_file(CONFIG_FILE, {})
        disk = disk if isinstance(disk, dict) else {}
        fallback = self.cfg if isinstance(self.cfg, dict) else {}
        out = {}
        for key in ('schedule', 'api', 'webui'):
            value = disk.get(key)
            if not isinstance(value, dict):
                value = fallback.get(key)
            out[key] = copy.deepcopy(value) if isinstance(value, dict) else {}
        return out

    def webui_get_settings(self):
        shared = self._shared_config_from_disk()
        api_conf = shared.get('api') or {}
        webui_conf = shared.get('webui') or {}
        sch = shared.get('schedule') or {}
        token = str(api_conf.get('token') or '')
        password = str(api_conf.get('password') or '')
        running_webui = self.webui_server is not None
        return {
            'ok': True,
            'schedule': {
                'time': str(sch.get('time') or DEFAULT_SIGN_TIME),
                'retryEnabled': bool(sch.get('retryEnabled', True)),
                'retryIntervalMin': self._int_or(sch.get('retryIntervalMin'), 60),
                'retryMax': self._int_or(sch.get('retryMax'), 6),
                'retryDeadline': str(sch.get('retryDeadline') or '23:30'),
                'catchUp': bool(sch.get('catchUp', True)),
            },
            'api': {
                'enabled': bool(api_conf.get('enabled', True)),
                'host': str(api_conf.get('host') or (API.DEFAULT_HOST if API else '127.0.0.1')),
                'port': self._int_or(api_conf.get('port'), API.DEFAULT_PORT if API else 8791),
                'hasToken': bool(token),
                'tokenMasked': mask_token(token) if token else '',
                'hasPassword': bool(password),
                'running': self.api_server is not None,
            },
            'webui': {
                'enabled': bool(webui_conf.get('enabled', False)),
                'host': str(webui_conf.get('host') or (WEBUI.DEFAULT_HOST if WEBUI else '127.0.0.1')),
                'port': self._int_or(webui_conf.get('port'), WEBUI.DEFAULT_PORT if WEBUI else 8792),
                'running': running_webui,
                'url': ('http://%s:%d' % (self.webui_server.host, self.webui_server.port))
                       if running_webui else '',
                'initialized': bool(self.webui_auth.initialized())
                               if self.webui_auth is not None else False,
            },
            'startup': {
                'enabled': bool(startup_enabled()),
                'supported': os.name == 'nt',
            },
        }

    def webui_update_schedule(self, data):
        data = data if isinstance(data, dict) else {}
        hhmm = parse_hhmm(str(data.get('time') or '').strip())
        if hhmm is None:
            return {'ok': False, 'error': '签到时间格式应为 HH:MM，例如 00:02'}
        deadline = parse_hhmm(str(data.get('retryDeadline') or '').strip())
        if deadline is None:
            return {'ok': False, 'error': '补签截止时间格式应为 HH:MM，例如 23:30'}

        def int_field(key, lo, hi, label):
            try:
                value = int(data.get(key))
            except (TypeError, ValueError):
                return None, '%s 需要是整数' % label
            if not lo <= value <= hi:
                return None, '%s 需在 %d~%d 之间' % (label, lo, hi)
            return value, ''

        interval, err = int_field('retryIntervalMin', 5, 720, '补签间隔')
        if err:
            return {'ok': False, 'error': err}
        retry_max, err = int_field('retryMax', 1, 30, '补签次数')
        if err:
            return {'ok': False, 'error': err}
        schedule = {
            'time': '%02d:%02d' % hhmm,
            'retryEnabled': bool(data.get('retryEnabled', True)),
            'retryIntervalMin': interval,
            'retryMax': retry_max,
            'retryDeadline': '%02d:%02d' % deadline,
            'catchUp': bool(data.get('catchUp', True)),
        }
        self.msgq.put(('api_cmd', {'action': 'apply_schedule', 'schedule': schedule}))
        return {'ok': True, 'schedule': schedule, 'message': '定时设置已保存'}

    def webui_update_api(self, data):
        data = data if isinstance(data, dict) else {}
        cur = self._shared_config_from_disk().get('api') or {}
        new = {
            'enabled': bool(data.get('enabled', cur.get('enabled', True))),
            'host': str(cur.get('host') or (API.DEFAULT_HOST if API else '127.0.0.1')),
            'port': self._int_or(cur.get('port'), API.DEFAULT_PORT if API else 8791),
            'token': str(cur.get('token') or ''),
            'password': str(cur.get('password') or ''),
        }
        if 'host' in data:
            host = str(data.get('host') or '').strip()
            err = (WEBUI.validate_host(host) if WEBUI is not None
                   else ('' if re.fullmatch(r'[A-Za-z0-9.\-:]{1,64}', host or '') else '监听地址格式不正确'))
            if err:
                return {'ok': False, 'error': err}
            new['host'] = host
        if 'port' in data:
            if WEBUI is not None:
                port, err = WEBUI.validate_port(data.get('port'))
            else:
                try:
                    port = int(data.get('port'))
                    err = '' if 1 <= port <= 65535 else '端口范围 1~65535'
                except (TypeError, ValueError):
                    port, err = None, '端口需要是整数'
            if err:
                return {'ok': False, 'error': err}
            new['port'] = port
        if data.get('clearToken'):
            new['token'] = ''
        elif str(data.get('token') or '').strip():
            new['token'] = str(data.get('token')).strip()[:200]
        if data.get('clearPassword'):
            new['password'] = ''
        elif str(data.get('password') or '').strip():
            password = str(data.get('password')).strip()
            if len(password) < 8:
                return {'ok': False, 'error': '通讯密码至少 8 位'}
            new['password'] = password[:200]
        webui_conf = self._shared_config_from_disk().get('webui') or {}
        if (new['enabled'] and bool(webui_conf.get('enabled', False))
                and new['port'] == self._int_or(webui_conf.get('port'), 8792)):
            return {'ok': False, 'error': '接口端口不能与 WebUI 端口相同'}
        self.msgq.put(('api_cmd', {'action': 'apply_api', 'api': new}))
        return {'ok': True, 'message': '接口配置已保存，接口正在按新配置重启'}

    def webui_update_webui(self, data):
        data = data if isinstance(data, dict) else {}
        cur = self._shared_config_from_disk().get('webui') or {}
        new = {
            'enabled': bool(data.get('enabled', cur.get('enabled', False))),
            'host': str(cur.get('host') or (WEBUI.DEFAULT_HOST if WEBUI else '127.0.0.1')),
            'port': self._int_or(cur.get('port'), WEBUI.DEFAULT_PORT if WEBUI else 8792),
        }
        if 'host' in data:
            host = str(data.get('host') or '').strip()
            err = (WEBUI.validate_host(host) if WEBUI is not None
                   else ('' if re.fullmatch(r'[A-Za-z0-9.\-:]{1,64}', host or '') else '监听地址格式不正确'))
            if err:
                return {'ok': False, 'error': err}
            new['host'] = host
        if 'port' in data:
            if WEBUI is not None:
                port, err = WEBUI.validate_port(data.get('port'))
            else:
                try:
                    port = int(data.get('port'))
                    err = '' if 1 <= port <= 65535 else '端口范围 1~65535'
                except (TypeError, ValueError):
                    port, err = None, '端口需要是整数'
            if err:
                return {'ok': False, 'error': err}
            new['port'] = port
        api_conf = self._shared_config_from_disk().get('api') or {}
        if (new['enabled'] and bool(api_conf.get('enabled', True))
                and new['port'] == self._int_or(api_conf.get('port'), 8791)):
            return {'ok': False, 'error': 'WebUI 端口不能与机器人接口端口相同'}
        self.msgq.put(('api_cmd', {'action': 'apply_webui', 'webui': new}))
        if new['enabled']:
            message = 'WebUI 配置已保存，服务正在重启'
        else:
            message = 'WebUI 已关闭，可在桌面面板的「WebUI」页签重新开启'
        return {'ok': True, 'message': message}

    def webui_update_startup(self, data):
        """开机自启动（写入 Windows「启动」文件夹快捷方式）。"""
        data = data if isinstance(data, dict) else {}
        want = bool(data.get('enabled'))
        ok, msg = set_startup_enabled(want)
        if not ok:
            return {'ok': False, 'error': msg, 'message': msg}
        self.msgq.put(('api_cmd', {'action': 'sync_startup', 'enabled': want}))
        return {'ok': True, 'enabled': want, 'message': msg}

    # 与 WorkTraeWebUIServer 约定的后端方法名（HTTP 线程调用）
    def get_settings(self):
        return self.webui_get_settings()

    def update_schedule(self, data):
        return self.webui_update_schedule(data)

    def update_api(self, data):
        return self.webui_update_api(data)

    def update_webui(self, data):
        return self.webui_update_webui(data)

    def update_startup(self, data):
        return self.webui_update_startup(data)

    # ---------- WebUI 用户管理（桌面面板直接读写 data/worktrae_webui.json） ----------
    def _get_webui_auth(self):
        if WEBUI is None:
            messagebox.showerror('缺少模块', '同目录下找不到 worktrae_webui.py。', parent=self)
            return None
        if self.webui_auth is None:
            try:
                self.webui_auth = WEBUI.AuthStore(paths.webui_auth_file())
            except Exception as e:                      # noqa: BLE001
                messagebox.showerror('读取失败', str(e), parent=self)
                return None
        return self.webui_auth

    def _refresh_webui_users(self):
        if not hasattr(self, 'webui_users_tree'):
            return
        auth = self.webui_auth
        users = []
        if auth is not None:
            try:
                users = auth.list_users()
            except Exception:
                users = []
        tree = self.webui_users_tree
        for iid in tree.get_children():
            tree.delete(iid)
        role_labels = {'admin': '管理员', 'operator': '操作员', 'viewer': '只读'}
        self._webui_users = {}
        for item in users:
            uid = str(item.get('id') or '')
            self._webui_users[uid] = item
            tree.insert('', 'end', iid=uid, values=(
                str(item.get('username') or ''),
                str(item.get('displayName') or ''),
                role_labels.get(str(item.get('role') or ''), str(item.get('role') or '')),
                '启用' if item.get('enabled', True) else '停用',
                str(item.get('lastLoginAt') or '从未登录').replace('T', ' ')[:19],
            ))
        if hasattr(self, 'var_webui_user_info'):
            self.var_webui_user_info.set('共 %d 个用户' % len(users))

    def _selected_webui_user(self, action='操作'):
        sel = self.webui_users_tree.selection() if hasattr(self, 'webui_users_tree') else ()
        if not sel:
            messagebox.showinfo(action, '请先在用户列表里选中一个用户。', parent=self)
            return None
        return self._webui_users.get(sel[0])

    def _webui_add_user(self):
        auth = self._get_webui_auth()
        if auth is None:
            return
        dlg = WebUserDialog(self, None)
        data = dlg.result
        if not data:
            return
        try:
            existing = auth.list_users()
        except Exception:
            existing = []
        if not existing and data['role'] != 'admin':
            if not messagebox.askyesno(
                    '还没有管理员',
                    '这是第一个 WebUI 用户，选「操作员 / 只读」将没有管理员能管理系统。\n'
                    '仍然继续吗？', parent=self):
                return
        res = auth.create_user('桌面面板', data['username'], data['password'],
                               data['role'], data['displayName'])
        if not res.get('ok'):
            messagebox.showwarning('添加失败', res.get('message') or res.get('error') or '添加失败',
                                   parent=self)
            return
        self.log_ui('已添加 WebUI 用户：%s' % data['username'], 'ok')
        self._refresh_webui_users()
        self._update_webui_status_label()

    def _webui_edit_user(self):
        auth = self._get_webui_auth()
        if auth is None:
            return
        user = self._selected_webui_user('编辑用户')
        if not user:
            return
        dlg = WebUserDialog(self, user)
        data = dlg.result
        if not data:
            return
        patch = {'displayName': data['displayName'], 'role': data['role'],
                 'enabled': data['enabled']}
        if data.get('password'):
            patch['password'] = data['password']
        res = auth.update_user('', '桌面面板', str(user.get('id') or ''), patch)
        if not res.get('ok'):
            messagebox.showwarning('修改失败', res.get('message') or '修改失败', parent=self)
            return
        self.log_ui('已更新 WebUI 用户：%s' % (user.get('username') or ''), 'ok')
        self._refresh_webui_users()

    def _webui_toggle_user(self):
        auth = self._get_webui_auth()
        if auth is None:
            return
        user = self._selected_webui_user('启用/停用')
        if not user:
            return
        new_enabled = not bool(user.get('enabled', True))
        res = auth.update_user('', '桌面面板', str(user.get('id') or ''),
                               {'enabled': new_enabled})
        if not res.get('ok'):
            messagebox.showwarning('操作失败', res.get('message') or '操作失败', parent=self)
            return
        self.log_ui('WebUI 用户 %s 已%s' % (
            user.get('username') or '', '启用' if new_enabled else '停用'), 'ok')
        self._refresh_webui_users()

    def _webui_delete_user(self):
        auth = self._get_webui_auth()
        if auth is None:
            return
        user = self._selected_webui_user('删除用户')
        if not user:
            return
        if not messagebox.askyesno(
                '删除用户',
                '确定删除 WebUI 用户「%s」吗？' % (user.get('username') or ''),
                parent=self):
            return
        res = auth.delete_user('', '桌面面板', str(user.get('id') or ''))
        if not res.get('ok'):
            messagebox.showwarning('删除失败', res.get('message') or '删除失败', parent=self)
            return
        self.log_ui('已删除 WebUI 用户：%s' % (user.get('username') or ''), 'ok')
        self._refresh_webui_users()

    def _save_webui_config(self):
        host = str(self.var_webui_host.get()).strip() or '127.0.0.1'
        if WEBUI is not None:
            err = WEBUI.validate_host(host)
        else:
            err = '' if re.fullmatch(r'[A-Za-z0-9.\-:]{1,64}', host) else '监听地址格式不正确'
        if err:
            messagebox.showwarning('WebUI 设置', err, parent=self)
            return False
        if WEBUI is not None:
            port_v, err = WEBUI.validate_port(self.var_webui_port.get())
        else:
            try:
                port_v = int(str(self.var_webui_port.get()).strip())
                err = '' if 1 <= port_v <= 65535 else '端口需要是 1~65535 的整数'
            except (TypeError, ValueError):
                port_v, err = None, '端口需要是 1~65535 的整数'
        if err:
            messagebox.showwarning('WebUI 设置', err, parent=self)
            return False
        enabled = bool(self.var_webui_enabled.get())
        api_conf = self.cfg.get('api') or {}
        if (enabled and bool(api_conf.get('enabled', True))
                and port_v == self._int_or(api_conf.get('port'), 8791)):
            messagebox.showwarning('WebUI 设置', 'WebUI 端口不能与机器人接口端口相同。', parent=self)
            return False
        new = {'enabled': enabled, 'host': host, 'port': port_v}
        old = copy.deepcopy(self.cfg.get('webui') or {})
        self.cfg['webui'] = new
        self.cfgs[self.vendor]['webui'] = copy.deepcopy(new)
        self._write_config_files()
        if old != new or (enabled and self.webui_server is None):
            self._restart_webui()
        else:
            self._update_webui_status_label()
        self._refresh_webui_users()
        self.log_ui('WebUI 设置已保存：%s' % self.var_webui_status.get(), 'ok')
        return True

    def _on_webui_toggle(self):
        if not self._save_webui_config():
            self.var_webui_enabled.set(bool((self.cfg.get('webui') or {}).get('enabled', False)))

    def _open_webui_page(self):
        server = self.webui_server
        if server is None:
            if not self._save_webui_config() or self.webui_server is None:
                messagebox.showinfo('WebUI 未运行',
                                    '请先启用 WebUI，并确认端口没有被占用。', parent=self)
                return
            server = self.webui_server
        host = server.host
        if host in ('0.0.0.0', '::', ''):
            host = '127.0.0.1'
        import webbrowser
        webbrowser.open('http://%s:%d' % (host, server.port))


    def _vendor_snapshot(self, vendor):
        cfg = self.cfgs.get(vendor) or {}
        state = read_state(vendor)
        done_map = state.get('done') or {}
        cooldowns = state.get('cooldown') or {}
        accounts = []
        for acc in cfg.get('accounts', []):
            key = acct_key(acc)
            rec = done_map.get(key) or {}
            left = cooldown_left(cooldowns.get(key))
            live = (acc.get('credits')
                    if str(acc.get('creditsDate') or '') == today_str() else None)
            if not acc.get('enabled', True):
                flag, text = 'off', '已停用'
            elif rec:
                if vendor == 'workbuddy' and rec.get('status') == '未开放':
                    flag, text = 'off', '未开放'
                else:
                    flag, text = 'done', '已签到'
            elif left > 0:
                flag, text = 'cooldown', '冷却中'
            else:
                flag, text = 'pending', '未签到'
            credits = live if live is not None else rec.get('credits')
            item = {
                'name': str(acc.get('name') or acc.get('uid') or '未命名'),
                'uid': str(acc.get('uid') or ''),
                'enabled': bool(acc.get('enabled', True)),
                'state': flag,
                'stateText': text,
                'cooldownMin': int((left + 59) // 60) if left > 0 else 0,
                'credits': credits if credits is not None else None,
            }
            if vendor == 'workbuddy':
                region = acc.get('region') or ('global' if 'ai' in str(acc.get('domain') or '').lower() else 'cn')
                item['region'] = region
                item['regionLabel'] = '国际版' if region == 'global' else '国内版'
                item['domain'] = str(acc.get('domain') or '')
            accounts.append(item)
        done, total = self.count_done(vendor)
        return {
            'vendor': vendor,
            'label': VENDOR_NAMES[vendor],
            'accounts': accounts,
            'progress': {'done': done, 'total': total,
                         'allDone': total > 0 and done >= total},
            'lastRun': self._last_run_summary.get(vendor) or None,
        }

    def _refresh_api_snapshot(self):
        """把当前状态整理成快照，HTTP 线程只读这份，不碰 Tk。"""
        vendors = {vendor: self._vendor_snapshot(vendor) for vendor in VENDORS}
        active = vendors[self.vendor]
        sch = self.cfg.get('schedule') or {}
        hhmm = parse_hhmm(sch.get('time'), DEFAULT_SIGN_HHMM)
        now = bj_now()
        nxt = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if nxt <= now:
            nxt += timedelta(days=1)
        snapshot = {
            'ok': True,
            'version': APP_VERSION,
            'time': now.isoformat(timespec='seconds'),
            'today': today_str(),
            'vendor': self.vendor,
            'vendorLabel': VENDOR_NAMES[self.vendor],
            'panel': {'running': bool(self.running), 'hidden': self._is_hidden(),
                      'pid': os.getpid(),
                      'tray': bool(self.tray is not None and self.tray.ok),
                      'runningVendor': self._run_vendor},
            'progress': active['progress'],
            'accounts': active['accounts'],
            'vendors': vendors,
            'schedule': {
                'time': '%02d:%02d' % hhmm,
                'retryEnabled': bool(sch.get('retryEnabled', True)),
                'retryIntervalMin': int(sch.get('retryIntervalMin') or 60),
                'retryMax': int(sch.get('retryMax') or 6),
                'retryDeadline': str(sch.get('retryDeadline') or '23:30'),
                'catchUp': bool(sch.get('catchUp', True)),
                'nextRun': nxt.isoformat(timespec='seconds'),
            },
            'lastRun': active.get('lastRun'),
            'api': {'version': getattr(API, 'API_VERSION', '')},
        }
        with self._api_lock:
            self._api_snapshot = snapshot

    # ---------- 接口回调（HTTP 线程调用，只能读快照 / 投递队列） ----------
    def status(self):
        with self._api_lock:
            return copy.deepcopy(self._api_snapshot)

    def accounts(self, vendor=None, fresh=False):
        snap = self.status()
        vendor = vendor or snap.get('vendor') or self.vendor
        if vendor == 'all':
            out = []
            for name in VENDORS:
                entries = ((snap.get('vendors') or {}).get(name, {}) or {}).get('accounts') or []
                if fresh and entries:
                    entries = self._with_live_credits(name, entries)
                for item in entries:
                    row = dict(item)
                    row['vendor'] = name
                    row['vendorLabel'] = VENDOR_NAMES[name]
                    out.append(row)
            return out
        if vendor != (snap.get('vendor') or self.vendor):
            items = ((snap.get('vendors') or {}).get(vendor, {}) or {}).get('accounts') or []
        else:
            items = snap.get('accounts') or []
        if fresh and items:
            items = self._with_live_credits(vendor, items)
        return items

    def _with_live_credits(self, vendor, items):
        """实时查询余额后覆盖列表里的缓存值；查不到就留空，不回放旧余额。"""
        live_rows = self._live_credits(vendor)
        values = {row['key']: row['value'] for row in live_rows}
        out = []
        for item in items:
            row = dict(item)
            key = acct_key(row)
            if key in values:
                value = values[key]
                if value is None:
                    row['credits'] = None
                    row['creditsError'] = '查询失败'
                else:
                    row['credits'] = round(float(value), 2)
                    row.pop('creditsError', None)
            else:
                row['credits'] = None
            out.append(row)
        if live_rows:
            self.msgq.put(('credits_live', {'vendor': vendor, 'values': live_rows}))
        return out

    def _live_credits(self, vendor):
        """实时查询该平台每个账号当前积分（HTTP 线程调用，不碰 Tk 控件）。

        返回 [{'key', 'uid', 'name', 'value'}]；查询失败 value 为 None。
        """
        cfg = self.cfgs.get(vendor) or {}
        try:
            accounts = [copy.deepcopy(a) for a in (cfg.get('accounts') or [])
                        if isinstance(a, dict)]
        except Exception:                                    # noqa: BLE001
            accounts = []
        rows = [{'key': acct_key(acc), 'uid': str(acc.get('uid') or ''),
                 'name': acc.get('name'), 'value': None} for acc in accounts]
        if not accounts:
            return rows
        import contextlib
        import io
        deadline = time.monotonic() + 25
        if vendor == 'workbuddy':
            if WB is None:
                return rows
            cache = WB.load_cache()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    WB.apply_cache(accounts, cache)
            except Exception:                                # noqa: BLE001
                pass
            for row, acc in zip(rows, accounts):
                if time.monotonic() >= deadline:
                    break
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        row['value'] = WB.fetch_credits(acc, cache, timeout=6)
                except Exception:                            # noqa: BLE001
                    row['value'] = None
            return rows
        try:
            import trae_checkin as checkin
            cache = checkin.load_cache()
        except Exception:                                    # noqa: BLE001
            return rows
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                checkin.apply_cache(accounts, cache)
        except Exception:                                    # noqa: BLE001
            pass
        for row, acc in zip(rows, accounts):
            if time.monotonic() >= deadline:
                break
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    row['value'] = checkin.fetch_credits(acc, cache, timeout=6)
            except Exception:                                # noqa: BLE001
                row['value'] = None
        return rows

    def _on_live_credits(self, payload):
        """把接口实时查到的余额与续期后的 token 合并回面板配置（界面线程）。"""
        vendor = payload.get('vendor') or self.vendor
        cfg = self.cfgs.get(vendor) or {}
        by_key = {acct_key(a): a for a in (cfg.get('accounts') or [])}
        changed = False
        for item in payload.get('values') or []:
            value = item.get('value')
            if value is None:
                continue
            acc = by_key.get(str(item.get('key') or ''))
            if acc is None:
                continue
            try:
                value = round(float(value), 2)
            except (TypeError, ValueError):
                continue
            if acc.get('credits') != value or str(acc.get('creditsDate') or '') != today_str():
                acc['credits'] = value
                acc['creditsDate'] = today_str()
                changed = True
        if changed:
            if vendor == self.vendor:
                self.save_config(silent=True)
                self.refresh_status()
            else:
                self._write_config_file(vendor, cfg)
        self._sync_tokens_from_cache(vendor)
        self._refresh_api_snapshot()

    def schedule(self):
        return self.status().get('schedule') or {}

    def trigger(self, reason='外部触发', vendor=None):
        vendor = vendor or self.vendor
        if vendor not in VENDORS:
            return {'ok': False, 'error': '没有这个平台：%s' % vendor}
        if self.running:
            return {'ok': False, 'error': '正在签到中，请稍后再试'}
        if self.extracting or self.web_running or self.switching:
            return {'ok': False, 'error': '面板正在读账号 / 授权 / 切换，稍后再试'}
        cfg = self.cfgs.get(vendor) or {}
        if not [a for a in cfg.get('accounts', []) if a.get('enabled', True)]:
            return {'ok': False, 'error': '%s 面板里没有启用的账号，先在客户端读取本机账号' % VENDOR_NAMES[vendor]}
        self.msgq.put(('api_cmd', {'action': 'checkin', 'reason': reason, 'vendor': vendor}))
        return {'ok': True, 'accepted': True, 'vendor': vendor,
                'message': '已排入 %s 签到队列' % VENDOR_NAMES[vendor]}

    def set_schedule(self, text):
        hhmm = parse_hhmm(text)
        if hhmm is None:
            return {'ok': False, 'error': '时间格式应为 HH:MM，例如 00:02'}
        pretty = '%02d:%02d' % hhmm
        self.msgq.put(('api_cmd', {'action': 'schedule', 'time': pretty}))
        return {'ok': True, 'time': pretty, 'message': '已更新定时时间'}

    def logs(self, limit=50):
        path = os.path.join(LOG_DIR, today_str() + '.log')
        try:
            with open(path, 'rb') as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 256 * 1024))       # 只看尾部，日志再大也不卡
                text = f.read().decode('utf-8', 'replace')
        except Exception:
            return []
        return text.splitlines()[-int(limit):]

    def _on_api_cmd(self, payload):
        action = str(payload.get('action') or '')
        if action == 'checkin':
            vendor = str(payload.get('vendor') or self.vendor)
            raw_reason = str(payload.get('reason') or '远程触发')
            reason = raw_reason if raw_reason.startswith('WebUI') else 'AstrBot：%s' % raw_reason
            started = self.start_run(reason, interactive=False, vendor=vendor)
            self.log_ui('外部接口请求 %s 签到，%s' % (
                VENDOR_NAMES.get(vendor, vendor), '已受理' if started else '未能受理'),
                'head' if started else 'warn')
        elif action == 'schedule':
            text = str(payload.get('time') or '')
            if parse_hhmm(text):
                self.var_time.set(text)
                self.save_config(silent=True)
                self._refresh_api_snapshot()
                self.log_ui('外部接口把定时签到改为 %s' % text, 'ok')
        elif action == 'apply_schedule':
            sch = payload.get('schedule') or {}
            try:
                self.var_time.set(str(sch.get('time') or DEFAULT_SIGN_TIME))
                self.var_retry.set(bool(sch.get('retryEnabled', True)))
                self.var_retry_min.set(str(sch.get('retryIntervalMin') or 60))
                self.var_retry_max.set(str(sch.get('retryMax') or 6))
                self.var_deadline.set(str(sch.get('retryDeadline') or '23:30'))
                self.var_catchup.set(bool(sch.get('catchUp', True)))
                if self.save_config(silent=True):
                    self._refresh_api_snapshot()
                    self.log_ui('WebUI 更新了定时设置：%s' % self.var_time.get(), 'ok')
            except Exception as e:                      # noqa: BLE001
                self.log_ui('WebUI 定时设置应用失败：%s' % e, 'err')
        elif action == 'apply_api':
            api_conf = payload.get('api')
            if isinstance(api_conf, dict):
                self.cfg['api'] = dict(api_conf)
                self._write_config_files()
                self._apply_config_to_widgets()
                self._restart_api()
                self._refresh_api_snapshot()
                self.log_ui('WebUI 更新了机器人接口配置', 'ok')
        elif action == 'apply_webui':
            webui_conf = payload.get('webui')
            if isinstance(webui_conf, dict):
                self.cfg['webui'] = dict(webui_conf)
                self._write_config_files()
                self._apply_config_to_widgets()
                self.log_ui('WebUI 更新了 WebUI 服务配置，正在重启', 'ok')
                # 先让 HTTP 响应写回浏览器，再重启服务
                self.after(350, self._restart_webui)
        elif action == 'sync_startup':
            self.var_startup.set(bool(payload.get('enabled')))
            self.log_ui('WebUI 更新了开机自启动：%s' % (
                '开启' if payload.get('enabled') else '关闭'), 'ok')

    # ---------- 主题与基础控件 ----------
    def _init_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use('clam')
        except Exception:
            pass
        self._ttk = style

    def apply_theme(self, name, save=True):
        if name not in THEMES:
            name = 'light'
        self.theme_name = name
        self.t = THEMES[name]
        t = self.t
        try:
            self.configure(bg=t['bg'])
        except tk.TclError:
            pass
        style = self._ttk
        try:
            style.configure('.', background=t['bg'], foreground=t['fg'],
                            font=(UI_FONT, 9))
            style.configure('TFrame', background=t['bg'])
            style.configure('TLabel', background=t['bg'], foreground=t['fg'],
                            font=(UI_FONT, 9))
            style.configure('Muted.TLabel', background=t['bg'], foreground=t['muted'],
                            font=(UI_FONT, 9))
            style.configure('TLabelframe', background=t['bg'], foreground=t['fg'])
            style.configure('TLabelframe.Label', background=t['bg'], foreground=t['fg'])
            style.configure('TButton', padding=(5, 2), font=(UI_FONT, 9))
            style.configure('TCheckbutton', background=t['bg'], foreground=t['fg'],
                            font=(UI_FONT, 9))
            style.configure('TRadiobutton', background=t['bg'], foreground=t['fg'],
                            font=(UI_FONT, 9))
            style.configure('TNotebook', background=t['bg'])
            style.configure('TNotebook.Tab', padding=(8, 3), font=(UI_FONT, 9))
            style.configure('Treeview', background=t['panel'], fieldbackground=t['panel'],
                            foreground=t['fg'], font=(UI_FONT, 9), rowheight=22)
            style.map('Treeview', background=[('selected', t['sel'])],
                      foreground=[('selected', t['fg'])])
            style.configure('Treeview.Heading', background=t['bg'], foreground=t['fg'],
                            font=(UI_FONT, 9, 'bold'))
            style.configure('TEntry', fieldbackground=t['panel'], foreground=t['fg'],
                            font=(UI_FONT, 9))
            style.configure('TCombobox', fieldbackground=t['panel'], foreground=t['fg'],
                            font=(UI_FONT, 9))
        except Exception:
            pass
        if hasattr(self, 'settings_canvas'):
            try:
                self.settings_canvas.configure(bg=t['bg'])
            except tk.TclError:
                pass
        for name_txt in ('txt_dev_key', 'txt_dev_pub'):
            widget = getattr(self, name_txt, None)
            if widget is not None:
                try:
                    widget.configure(bg=t['panel'], fg=t['fg'], insertbackground=t['fg'])
                except tk.TclError:
                    pass
        if hasattr(self, 'log_text'):
            self.log_text.configure(bg=t['log_bg'], fg=t['log_fg'],
                                    insertbackground=t['log_fg'])
            for tag, key in (('ok', 'ok'), ('err', 'err'), ('warn', 'warn'),
                             ('dim', 'muted'), ('head', 'accent')):
                self.log_text.tag_configure(tag, foreground=t[key])
        if hasattr(self, 'row_menu'):
            try:
                self.row_menu.configure(bg=t['panel'], fg=t['fg'],
                                        activebackground=t['sel'], activeforeground=t['fg'])
            except tk.TclError:
                pass
        if hasattr(self, 'var_theme_now'):
            self.var_theme_now.set('当前：%s' % ('浅色' if name == 'light' else '深色'))
        if hasattr(self, 'var_theme_choice'):
            self.var_theme_choice.set(name)
        if hasattr(self, 'account_list'):
            self.account_list.refresh_theme(t)
        if save:
            for vendor in VENDORS:
                self.cfgs[vendor].setdefault('ui', {})['theme'] = name
                self.cfgs[vendor]['ui']['vendor'] = self.vendor
            self.save_config(silent=True)
            self.var_footer.set('已切换到%s主题' % ('浅色' if name == 'light' else '深色'))

    # ---------- 界面构建（纯 ttk） ----------
    def _build_header(self):
        bar = ttk.Frame(self, padding=(10, 8, 10, 2))
        bar.pack(fill='x')
        self.var_header_title = tk.StringVar(value=APP_TITLE)
        ttk.Label(bar, textvariable=self.var_header_title,
                  font=(UI_FONT, 12, 'bold')).pack(side='left')
        ttk.Label(bar, text=APP_VERSION, style='Muted.TLabel').pack(side='left', padx=(6, 0))

        ttk.Label(bar, text='平台：').pack(side='left', padx=(16, 0))
        self.var_vendor = tk.StringVar(value=self.vendor)
        for vendor in VENDORS:
            ttk.Radiobutton(bar, text=VENDOR_NAMES[vendor], value=vendor,
                            variable=self.var_vendor,
                            command=lambda: self.switch_vendor(self.var_vendor.get())).pack(
                side='left')

        self.btn_run = ttk.Button(bar, text='立即签到',
                                  command=lambda: self.start_run('手动'))
        self.btn_run.pack(side='right')
        ttk.Button(bar, text='保存配置', command=self.save_config).pack(
            side='right', padx=(0, 6))

        status = ttk.Frame(self, padding=(10, 0, 10, 4))
        status.pack(fill='x')
        self.var_chip_status = tk.StringVar(value='今日 0/0 已签到')
        self.var_chip_next = tk.StringVar(value='下次自动：--:--')
        ttk.Label(status, textvariable=self.var_chip_status).pack(side='left')
        ttk.Label(status, textvariable=self.var_chip_next,
                  style='Muted.TLabel').pack(side='left', padx=(16, 0))

    def _build_action_bar(self):
        bar = ttk.Frame(self, padding=(10, 2, 10, 6))
        bar.pack(fill='x')
        for text, command in (
                ('读取本机账号', lambda: self.extract_accounts(False)),
                ('添加账号', self.add_account),
                ('编辑', self.edit_account),
                ('重命名', self.rename_account),
                ('启用/停用', self.toggle_account),
                ('删除', self.delete_account),
                ('刷新', self.refresh_list)):
            ttk.Button(bar, text=text, command=command).pack(side='left', padx=(0, 5))
        ttk.Separator(self).pack(fill='x')

    def _build_footer(self):
        bar = ttk.Frame(self, padding=(10, 4))
        bar.pack(fill='x', side='bottom')
        self.var_footer = tk.StringVar(value='准备就绪')
        ttk.Label(bar, textvariable=self.var_footer).pack(side='left')
        self.var_footer_right = tk.StringVar(value='')
        ttk.Label(bar, textvariable=self.var_footer_right).pack(side='right')

    def _build_tabs(self):
        self.main_tabs = ttk.Notebook(self)
        self.main_tabs.pack(fill='both', expand=True, padx=8, pady=(6, 0))
        self.page_accounts = ttk.Frame(self.main_tabs, padding=8)
        self.page_settings = ttk.Frame(self.main_tabs, padding=8)
        self.page_webui = ttk.Frame(self.main_tabs, padding=8)
        self.page_log = ttk.Frame(self.main_tabs, padding=8)
        self.main_tabs.add(self.page_accounts, text=' 账号 ')
        self.main_tabs.add(self.page_settings, text=' 设置 ')
        self.main_tabs.add(self.page_webui, text=' WebUI ')
        self.main_tabs.add(self.page_log, text=' 运行日志 ')
        self._build_accounts_page(self.page_accounts)
        self._build_settings_page(self.page_settings)
        self._build_webui_page(self.page_webui)
        self._build_log_page(self.page_log)
        self.main_tabs.select(self.page_accounts)

    def _build_accounts_page(self, page):
        top = ttk.Frame(page)
        top.pack(fill='x', pady=(0, 6))
        left = ttk.Frame(top)
        left.pack(side='left')
        self._accounts_left = left
        ttk.Label(left, text='账号列表', font=(UI_FONT, 10, 'bold')).pack(side='left')
        self.wb_region_filter = RegionFilter(left, command=self.refresh_status)
        self.var_show_tokens = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text='显示凭据', variable=self.var_show_tokens,
                        command=self.refresh_status).pack(side='right')

        # 先占住底部，窗口再矮也不会把底部按钮/提示挤掉
        self.hint_label = ttk.Label(page, text='', style='Muted.TLabel',
                                    wraplength=880, justify='left')
        self.hint_label.pack(side='bottom', fill='x', pady=(4, 0))
        bottom = ttk.Frame(page)
        bottom.pack(side='bottom', fill='x', pady=(6, 0))
        self.var_live_account = tk.StringVar(value='')
        ttk.Label(bottom, textvariable=self.var_live_account,
                  style='Muted.TLabel').pack(side='left')
        self.btn_switch = ttk.Button(bottom, text='切换到此账号',
                                     command=self.switch_to_selected)
        self.btn_switch.pack(side='right')
        self.var_account_count = tk.StringVar(value='共 0 个账号')
        ttk.Label(bottom, textvariable=self.var_account_count).pack(side='right', padx=(0, 8))

        wrap = ttk.Frame(page)
        wrap.pack(fill='both', expand=True)
        self.account_list = AccountList(wrap, self,
                                        on_activate=lambda key: self.edit_account(),
                                        on_context=self._on_account_context)
        self.account_list.pack(fill='both', expand=True)
        self._build_row_menu()

    def _section(self, parent, title):
        box = ttk.LabelFrame(parent, text=title, padding=8)
        box.pack(fill='x', pady=(0, 10))
        return box

    def _build_settings_page(self, page):
        self.settings_canvas = tk.Canvas(page, highlightthickness=0, bd=0, height=80)
        vsb = ttk.Scrollbar(page, orient='vertical', command=self.settings_canvas.yview)
        inner = ttk.Frame(self.settings_canvas, padding=2)
        inner.bind('<Configure>', lambda e: self.settings_canvas.configure(
            scrollregion=self.settings_canvas.bbox('all')))
        win = self.settings_canvas.create_window((0, 0), window=inner, anchor='nw')
        self.settings_canvas.configure(yscrollcommand=vsb.set)
        self.settings_canvas.bind('<Configure>', lambda e: self.settings_canvas.itemconfigure(
            win, width=e.width))
        self.settings_canvas.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')

        # 定时签到
        body = self._section(inner, '定时签到')
        row = ttk.Frame(body)
        row.pack(fill='x')
        ttk.Label(row, text='每天').pack(side='left')
        self.var_time = tk.StringVar(value=DEFAULT_SIGN_TIME)
        ttk.Entry(row, textvariable=self.var_time, width=7).pack(side='left', padx=6)
        ttk.Label(row, text='自动签到（北京时间，建议 00:02）').pack(side='left')
        row2 = ttk.Frame(body)
        row2.pack(fill='x', pady=(8, 0))
        self.var_startup = tk.BooleanVar(value=startup_enabled())
        ttk.Checkbutton(row2, text='开机自动启动面板（登录 Windows 后自动运行）', variable=self.var_startup,
                        command=self._toggle_startup).pack(side='left')
        row3 = ttk.Frame(body)
        row3.pack(fill='x', pady=(6, 0))
        self.var_catchup = tk.BooleanVar(value=True)
        ttk.Checkbutton(row3, text='设备启动 / 首次打开面板时自动补签今天还没签的账号',
                        variable=self.var_catchup).pack(side='left')
        ttk.Label(body, text='关闭窗口只是收进托盘，签到与补签照常运行；退出请右键托盘图标。',
                  style='Muted.TLabel').pack(anchor='w', pady=(6, 0))

        # 失败自动补签
        body = self._section(inner, '失败自动补签')
        row = ttk.Frame(body)
        row.pack(fill='x')
        self.var_retry = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text='启用', variable=self.var_retry).pack(side='left')
        ttk.Label(row, text='每').pack(side='left', padx=(12, 0))
        self.var_retry_min = tk.StringVar(value='60')
        ttk.Entry(row, textvariable=self.var_retry_min, width=5).pack(side='left', padx=4)
        ttk.Label(row, text='分钟重试，最多').pack(side='left')
        self.var_retry_max = tk.StringVar(value='6')
        ttk.Entry(row, textvariable=self.var_retry_max, width=4).pack(side='left', padx=4)
        ttk.Label(row, text='次，截止').pack(side='left')
        self.var_deadline = tk.StringVar(value='23:30')
        ttk.Entry(row, textvariable=self.var_deadline, width=7).pack(side='left', padx=4)
        self._retry_hint = ttk.Label(body, text='', style='Muted.TLabel',
                                     wraplength=880, justify='left')
        self._retry_hint.pack(anchor='w', pady=(6, 0))

        # 推送
        body = self._section(inner, '推送通知')
        grid = ttk.Frame(body)
        grid.pack(fill='x')
        self.var_qywx = tk.StringVar()
        self.var_plusplus = tk.StringVar()
        ttk.Label(grid, text='企业微信机器人 key').grid(row=0, column=0, sticky='e', padx=(0, 4), pady=3)
        ttk.Entry(grid, textvariable=self.var_qywx, width=40, show='*').grid(
            row=0, column=1, sticky='w', pady=3)
        ttk.Label(grid, text='PushPlus token').grid(row=1, column=0, sticky='e', padx=(0, 4), pady=3)
        ttk.Entry(grid, textvariable=self.var_plusplus, width=40, show='*').grid(
            row=1, column=1, sticky='w', pady=3)

        # 设备密钥 / WorkBuddy（按平台显示其一）
        self._device_holder = ttk.Frame(inner)
        self._device_holder.pack(fill='x')

        card = ttk.LabelFrame(self._device_holder, text='Trae 设备密钥', padding=8)
        self.trae_device_card = card
        ttk.Button(card, text='读取本机设备密钥',
                   command=self.extract_keys).pack(anchor='w')
        grid = ttk.Frame(card)
        grid.pack(fill='x', pady=(6, 0))
        self.var_dev_mid = tk.StringVar()
        self.var_dev_did = tk.StringVar()
        self.var_dev_name = tk.StringVar()
        self.var_dev_model = tk.StringVar()
        self.var_dev_brand = tk.StringVar()
        dev_fields = (('machineId', self.var_dev_mid, 22), ('设备号', self.var_dev_did, 18),
                      ('设备名', self.var_dev_name, 16), ('型号', self.var_dev_model, 14),
                      ('品牌', self.var_dev_brand, 12))
        for idx, (label, var, width) in enumerate(dev_fields):
            r, c = divmod(idx, 3)
            ttk.Label(grid, text=label).grid(row=r, column=c * 2, sticky='e',
                                             padx=(0, 4), pady=2)
            ttk.Entry(grid, textvariable=var, width=width).grid(
                row=r, column=c * 2 + 1, sticky='w', padx=(0, 12), pady=2)
        ttk.Label(card, text='设备私钥（PEM）', style='Muted.TLabel').pack(anchor='w', pady=(6, 2))
        self.txt_dev_key = tk.Text(card, height=3, wrap='char', font=(MONO_FONT, 8))
        self.txt_dev_key.pack(fill='x')
        ttk.Label(card, text='设备公钥（PEM）', style='Muted.TLabel').pack(anchor='w', pady=(6, 2))
        self.txt_dev_pub = tk.Text(card, height=3, wrap='char', font=(MONO_FONT, 8))
        self.txt_dev_pub.pack(fill='x')

        card = ttk.LabelFrame(self._device_holder, text='WorkBuddy 客户端登录态', padding=8)
        self.wb_info_card = card
        ttk.Button(card, text='重新读取本机 WorkBuddy 账号',
                   command=lambda: self.extract_accounts(False)).pack(anchor='w')
        self.var_wb_key_status = tk.StringVar(value='at-rest 密钥：启动面板后检查')
        ttk.Label(card, textvariable=self.var_wb_key_status, style='Muted.TLabel',
                  wraplength=880, justify='left').pack(anchor='w', pady=(6, 0))
        ttk.Label(card,
                  text='登录态位置：~/.workbuddy/auth/workbuddy-desktop.info（国内版）与 '
                       '~/.workbuddy-ai/auth/workbuddy-desktop-ai.info（国际版）。',
                  style='Muted.TLabel', wraplength=880, justify='left').pack(anchor='w', pady=(4, 0))

        # 配置与外观
        body = self._section(inner, '配置与外观')
        row = ttk.Frame(body)
        row.pack(fill='x')
        ttk.Label(row, text='主题').pack(side='left', padx=(0, 6))
        self.var_theme_choice = tk.StringVar(value=self.theme_name)
        ttk.Radiobutton(row, text='浅色', value='light', variable=self.var_theme_choice,
                        command=lambda: self.apply_theme('light')).pack(side='left')
        ttk.Radiobutton(row, text='深色', value='dark', variable=self.var_theme_choice,
                        command=lambda: self.apply_theme('dark')).pack(side='left', padx=(6, 0))
        self.var_theme_now = tk.StringVar(value='当前：浅色')
        ttk.Label(row, textvariable=self.var_theme_now,
                  style='Muted.TLabel').pack(side='left', padx=(10, 0))
        row2 = ttk.Frame(body)
        row2.pack(fill='x', pady=(8, 0))
        ttk.Button(row2, text='导出配置…', command=self.export_config).pack(side='left')
        ttk.Button(row2, text='导入配置…', command=self.import_config).pack(side='left', padx=(6, 0))
        ttk.Button(row2, text='打开配置文件夹', command=self.open_config_dir).pack(
            side='left', padx=(6, 0))
        self.var_cfg_path = tk.StringVar(value='配置文件：%s' % config_file_for(self.vendor))
        self.var_state_path = tk.StringVar(value='签到状态文件：%s' % state_file_for(self.vendor))
        ttk.Label(body, textvariable=self.var_cfg_path, style='Muted.TLabel').pack(
            anchor='w', pady=(8, 0))
        ttk.Label(body, textvariable=self.var_state_path, style='Muted.TLabel').pack(anchor='w')

        # 机器人接口
        body = self._section(inner, '机器人接口（AstrBot）')
        self.var_api_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(body, text='启用机器人接口', variable=self.var_api_enabled).pack(anchor='w')
        grid = ttk.Frame(body)
        grid.pack(fill='x', pady=(6, 0))
        self.var_api_host = tk.StringVar(value='127.0.0.1')
        self.var_api_port = tk.StringVar(value='8791')
        self.var_api_token = tk.StringVar(value='')
        self.var_api_password = tk.StringVar(value='')
        api_fields = (('监听地址', self.var_api_host, 16, ''),
                      ('端口', self.var_api_port, 8, ''),
                      ('接口令牌', self.var_api_token, 24, '*'),
                      ('通讯密码', self.var_api_password, 24, '*'))
        for idx, (label, var, width, show) in enumerate(api_fields):
            r, c = divmod(idx, 2)
            ttk.Label(grid, text=label).grid(row=r, column=c * 2, sticky='e',
                                             padx=(0, 4), pady=3)
            ttk.Entry(grid, textvariable=var, width=width, show=show).grid(
                row=r, column=c * 2 + 1, sticky='w', padx=(0, 12), pady=3)
        ttk.Label(body, text='通讯密码至少 8 位，设置后启用 AES-256-GCM 加密通讯；'
                             '修改后点顶部「保存配置」。',
                  style='Muted.TLabel').pack(anchor='w', pady=(6, 0))

    def _build_webui_page(self, page):
        svc = ttk.LabelFrame(page, text='WebUI 服务', padding=6)
        svc.pack(fill='x')
        self.var_webui_status = tk.StringVar(value='WebUI 未启用')
        self.var_webui_enabled = tk.BooleanVar(value=False)
        row = ttk.Frame(svc)
        row.pack(fill='x')
        ttk.Checkbutton(row, text='启用 WebUI 面板', variable=self.var_webui_enabled,
                        command=self._on_webui_toggle).pack(side='left')
        ttk.Label(row, textvariable=self.var_webui_status,
                  style='Muted.TLabel').pack(side='left', padx=(12, 0))

        row2 = ttk.Frame(svc)
        row2.pack(fill='x', pady=(6, 0))
        self.var_webui_host = tk.StringVar(value='127.0.0.1')
        self.var_webui_port = tk.StringVar(value='8792')
        ttk.Label(row2, text='监听地址').pack(side='left')
        ttk.Entry(row2, textvariable=self.var_webui_host, width=16).pack(side='left', padx=(4, 12))
        ttk.Label(row2, text='端口').pack(side='left')
        ttk.Entry(row2, textvariable=self.var_webui_port, width=7).pack(side='left', padx=(4, 12))
        ttk.Button(row2, text='保存并应用', command=self._save_webui_config).pack(side='left')
        ttk.Button(row2, text='打开浏览器', command=self._open_webui_page).pack(
            side='left', padx=(6, 0))

        self.var_webui_setup = tk.StringVar(value='')
        ttk.Label(svc, textvariable=self.var_webui_setup, style='Muted.TLabel',
                  wraplength=840, justify='left').pack(anchor='w', pady=(6, 0))

        users_box = ttk.LabelFrame(page, text='WebUI 用户管理', padding=6)
        users_box.pack(fill='both', expand=True, pady=(8, 0))
        bar = ttk.Frame(users_box)
        bar.pack(fill='x', pady=(0, 6))
        ttk.Button(bar, text='添加用户', command=self._webui_add_user).pack(side='left')
        ttk.Button(bar, text='编辑用户', command=self._webui_edit_user).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='启用/停用', command=self._webui_toggle_user).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='删除用户', command=self._webui_delete_user).pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='刷新', command=self._refresh_webui_users).pack(side='left', padx=(6, 0))
        self.var_webui_user_info = tk.StringVar(value='')
        ttk.Label(bar, textvariable=self.var_webui_user_info,
                  style='Muted.TLabel').pack(side='right')

        wrap = ttk.Frame(users_box)
        wrap.pack(fill='both', expand=True)
        cols = ('username', 'display', 'role', 'enabled', 'last')
        self.webui_users_tree = ttk.Treeview(wrap, columns=cols, show='headings',
                                             selectmode='browse', height=4)
        for cid, text, width, anchor in (
                ('username', '用户名', 140, 'w'), ('display', '显示名', 140, 'w'),
                ('role', '角色', 90, 'center'), ('enabled', '状态', 70, 'center'),
                ('last', '最近登录', 190, 'w')):
            self.webui_users_tree.heading(cid, text=text)
            self.webui_users_tree.column(cid, width=width, anchor=anchor,
                                         stretch=(cid == 'last'))
        vsb = ttk.Scrollbar(wrap, orient='vertical', command=self.webui_users_tree.yview)
        self.webui_users_tree.configure(yscrollcommand=vsb.set)
        self.webui_users_tree.pack(side='left', fill='both', expand=True)
        vsb.pack(side='right', fill='y')
        self.webui_users_tree.bind('<Double-1>', lambda e: self._webui_edit_user())

    def _build_log_page(self, page):
        bar = ttk.Frame(page)
        bar.pack(fill='x', pady=(0, 6))
        ttk.Button(bar, text='清空显示', command=self.clear_log).pack(side='left')
        ttk.Button(bar, text='打开日志文件夹', command=self.open_log_dir).pack(side='left', padx=(6, 0))
        self.var_autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='自动滚动', variable=self.var_autoscroll).pack(side='right')

        wrap = ttk.Frame(page)
        wrap.pack(fill='both', expand=True)
        self.log_text = tk.Text(wrap, height=10, wrap='none', font=(MONO_FONT, 9),
                                relief='flat', bd=1, state='disabled')
        vsb = ttk.Scrollbar(wrap, orient='vertical', command=self.log_text.yview)
        hsb = ttk.Scrollbar(wrap, orient='horizontal', command=self.log_text.xview)
        self.log_text.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side='right', fill='y')
        hsb.pack(side='bottom', fill='x')
        self.log_text.pack(side='left', fill='both', expand=True)

    def _style_vendor_buttons(self):
        if hasattr(self, 'var_vendor'):
            self.var_vendor.set(self.vendor)

    def switch_vendor(self, vendor):
        if vendor not in VENDORS or vendor == self.vendor:
            return
        if self.running or self.extracting or self.web_running or self.switching:
            self.log_ui('有任务在进行，等当前任务结束后再切换平台', 'warn')
            self._style_vendor_buttons()
            return
        self.save_config(silent=True)
        self.vendor = vendor
        self.cfg = self.cfgs[vendor]
        self.cfgs[vendor].setdefault('ui', {})['vendor'] = vendor
        self._apply_config_to_widgets()
        self._apply_vendor_view()
        self._write_config_files()
        self.refresh_status()
        self.refresh_live_account()
        self._log_vendor_context()
        if self.vendor == 'trae':
            self._auto_bind_accounts()
        if not self.cfg.get('accounts') and not self.selftest:
            self.after(200, lambda: self.extract_accounts(auto=True))
        elif self.enabled_accounts():
            self._credits_pending = True
            self.refresh_status()
            self.after(300, self._refresh_credits)

    def _log_vendor_context(self):
        if self.vendor == 'workbuddy':
            self.log_ui('已切到 WorkBuddy（国内版 / 国际版分组管理）', 'head')
            if WB is not None:
                self.log_ui('读取本机账号时：%s' % WB.key_status_text(), 'dim')
        else:
            self.log_ui('已切到 Trae', 'head')

    def _apply_vendor_view(self):
        name = VENDOR_NAMES[self.vendor]
        self.title('WorkTrae · %s 自动签到 %s' % (name, APP_VERSION))
        self.var_header_title.set('%s 自动签到' % name)
        if self.vendor == 'workbuddy':
            empty = ('还没有 WorkBuddy 账号', '点上方「读取本机账号」自动读取，或点「添加账号」')
            hint = ('小提示：国内版与国际版按分组分别管理、按版本筛选；「切换到此账号」只重写目标版本客户端的登录态并重启，'
                    '不会把国际版凭据写进国内版，也不会动聊天记录。双击一行可编辑。')
            retry_hint = ('WorkBuddy 失败多为登录态过期或网络抖动；按间隔自动补签，'
                          '截止时间前反复重试。')
        else:
            empty = ('还没有账号', '点上方「读取本机账号」自动读取，或手动添加')
            hint = ('小提示：每个账号必须对应它自己的客户端设备号；'
                    '缺设备号时点「读取本机账号」自动同步。双击一行可编辑。')
            retry_hint = ('命中 9074 的账号会被脚本冷却约 55 分钟，60 分钟重试一次刚好衔接；'
                          '全天多次补签可显著提高成功率。')
        self._style_vendor_buttons()
        if hasattr(self, 'hint_label'):
            self.hint_label.configure(text=hint)
        if hasattr(self, 'wb_region_filter'):
            if self.vendor == 'workbuddy':
                if not self.wb_region_filter.winfo_manager():
                    self.wb_region_filter.pack(in_=self._accounts_left, side='left', padx=(8, 0))
            else:
                self.wb_region_filter.pack_forget()
        if hasattr(self, 'account_list'):
            self.account_list._empty = empty
            self.account_list._draw_empty()
        if hasattr(self, '_retry_hint'):
            self._retry_hint.configure(text=retry_hint)
        if hasattr(self, 'trae_device_card') and hasattr(self, 'wb_info_card'):
            try:
                self.trae_device_card.pack_forget()
                self.wb_info_card.pack_forget()
            except tk.TclError:
                pass
            card = self.wb_info_card if self.vendor == 'workbuddy' else self.trae_device_card
            card.pack(fill='x')
        if hasattr(self, 'var_cfg_path'):
            self.var_cfg_path.set('配置文件：%s' % config_file_for(self.vendor))
            self.var_state_path.set('签到状态文件：%s' % state_file_for(self.vendor))
        if hasattr(self, 'var_wb_key_status') and WB is not None:
            try:
                self.var_wb_key_status.set('at-rest 密钥：%s' % WB.key_status_text())
            except Exception:
                self.var_wb_key_status.set('at-rest 密钥：未就绪')
        self._update_chips()

    # ---------- 配置 ----------
    def _read_config(self, vendor='trae'):
        defaults = copy.deepcopy(CONFIG_DEFAULTS if vendor == 'trae' else WORKBUDDY_CONFIG_DEFAULTS)
        disk = secure_store.load_config_file(config_file_for(vendor), {})
        if isinstance(disk, dict):
            for key, value in disk.items():
                if isinstance(value, dict) and isinstance(defaults.get(key), dict):
                    defaults[key].update(value)
                else:
                    defaults[key] = value
        if not isinstance(defaults.get('accounts'), list):
            defaults['accounts'] = []
        accounts = []
        for item in defaults['accounts']:
            if not isinstance(item, dict):
                continue
            if not (item.get('refreshToken') or item.get('accessToken')):
                continue
            acc = dict(item)
            acc['enabled'] = bool(acc.get('enabled', True))
            if vendor == 'workbuddy' and not acc.get('region'):
                acc['region'] = ('global' if 'ai' in str(acc.get('domain') or '').lower()
                                 else 'cn')
            accounts.append(acc)
        defaults['accounts'] = accounts
        if not isinstance(defaults.get('ui'), dict):
            defaults['ui'] = {'theme': 'light', 'vendor': 'trae'}
        defaults['ui'].setdefault('theme', 'light')
        if not isinstance(defaults.get('webui'), dict):
            defaults['webui'] = dict(CONFIG_DEFAULTS['webui'])
        defaults['webui'].setdefault('enabled', False)
        defaults['webui'].setdefault('host', '127.0.0.1')
        defaults['webui'].setdefault('port', 8792)
        if not isinstance(defaults.get('api'), dict):
            defaults['api'] = dict(CONFIG_DEFAULTS['api'])
        defaults['api'].setdefault('password', '')
        return defaults

    def load_config(self, vendor=None):
        vendor = vendor or self.vendor
        self.cfgs[vendor] = self._read_config(vendor)
        return self.cfgs[vendor]

    def _write_config_file(self, vendor, cfg):
        try:
            secure_store.save_config_file(config_file_for(vendor), cfg)
            return True
        except Exception as e:
            try:
                self.log_ui('%s 配置保存失败：%s' % (VENDOR_NAMES.get(vendor, vendor), e), 'err')
            except Exception:
                pass
            return False

    def _write_config_files(self):
        """确保 config/ 下两个配置文件都存在，并同步共享设置。"""
        active = self.cfg
        for vendor in VENDORS:
            cfg = self.cfgs[vendor]
            if vendor != self.vendor:
                for key in ('schedule', 'push', 'api', 'webui'):
                    if isinstance(active.get(key), dict):
                        cfg[key] = copy.deepcopy(active[key])
            cfg.setdefault('ui', {})
            cfg['ui']['theme'] = self.theme_name
            cfg['ui']['vendor'] = self.vendor
        ok = True
        for vendor in VENDORS:
            ok = self._write_config_file(vendor, self.cfgs[vendor]) and ok
        return ok

    def collect_config(self, strict=False):
        """把界面控件收集成当前平台的配置字典；strict=True 时格式错误抛 ValueError。"""
        def int_in(var, lo, hi, default, label):
            try:
                value = int(str(var.get()).strip())
            except Exception:
                value = None
            if value is None or not (lo <= value <= hi):
                if strict:
                    raise ValueError('%s 需要填 %d~%d 之间的整数' % (label, lo, hi))
                return default
            return value

        time_text = str(self.var_time.get()).strip()
        if parse_hhmm(time_text) is None:
            if strict:
                raise ValueError('签到时间格式应为 HH:MM，例如 00:02')
            time_text = CONFIG_DEFAULTS['schedule']['time']
        deadline_text = str(self.var_deadline.get()).strip()
        if parse_hhmm(deadline_text) is None:
            if strict:
                raise ValueError('补签截止时间格式应为 HH:MM，例如 23:30')
            deadline_text = CONFIG_DEFAULTS['schedule']['retryDeadline']

        defaults = CONFIG_DEFAULTS if self.vendor == 'trae' else WORKBUDDY_CONFIG_DEFAULTS
        api_host = str(self.var_api_host.get()).strip() or '127.0.0.1'
        webui_host = str(self.var_webui_host.get()).strip() or '127.0.0.1'
        host_re = re.compile(r'^[A-Za-z0-9.\-:]{1,64}$')
        if not host_re.match(api_host):
            if strict:
                raise ValueError('机器人接口监听地址格式不正确（例如 127.0.0.1 或 0.0.0.0）')
            api_host = '127.0.0.1'
        if not host_re.match(webui_host):
            if strict:
                raise ValueError('WebUI 监听地址格式不正确（例如 127.0.0.1 或 0.0.0.0）')
            webui_host = '127.0.0.1'
        api_port = int_in(self.var_api_port, 1, 65535, 8791, '机器人接口端口')
        webui_port = int_in(self.var_webui_port, 1, 65535, 8792, 'WebUI 端口')
        api_enabled = bool(self.var_api_enabled.get())
        webui_enabled = bool(self.var_webui_enabled.get())
        if api_enabled and webui_enabled and api_port == webui_port:
            if strict:
                raise ValueError('WebUI 端口不能与机器人接口端口相同')
            webui_port = 8792 if api_port != 8792 else 8793
        cfg = {
            'version': 1,
            'accounts': [dict(a) for a in self.cfg.get('accounts', [])],
            'push': {
                'qywxToken': self.var_qywx.get().strip(),
                'plusplusToken': self.var_plusplus.get().strip(),
            },
            'schedule': {
                'time': time_text,
                'retryEnabled': bool(self.var_retry.get()),
                'retryIntervalMin': int_in(self.var_retry_min, 5, 720, 60, '补签间隔'),
                'retryMax': int_in(self.var_retry_max, 1, 30, 6, '补签次数'),
                'retryDeadline': deadline_text,
                'catchUp': bool(self.var_catchup.get()),
            },
            'ui': {'theme': self.theme_name, 'vendor': self.vendor},
            'api': {
                'enabled': api_enabled,
                'host': api_host,
                'port': api_port,
                'token': self.var_api_token.get().strip(),
                'password': self.var_api_password.get().strip(),
            },
            'webui': {
                'enabled': webui_enabled,
                'host': webui_host,
                'port': webui_port,
            },
            'lastAutoDate': str(self.cfg.get('lastAutoDate') or ''),
        }
        if self.vendor == 'trae':
            cfg['device'] = {
                'keyPem': text_get(self.txt_dev_key),
                'pubPem': text_get(self.txt_dev_pub),
                'machineId': self.var_dev_mid.get().strip(),
                'deviceId': self.var_dev_did.get().strip(),
                'name': self.var_dev_name.get().strip(),
                'model': self.var_dev_model.get().strip(),
                'brand': self.var_dev_brand.get().strip(),
            }
        return cfg

    def save_config(self, silent=False, strict=False):
        try:
            cfg = self.collect_config(strict=strict)
        except ValueError as e:
            if not silent:
                messagebox.showwarning('配置有误', str(e), parent=self)
            return False
        old_api = copy.deepcopy(self.cfg.get('api') or {})
        old_webui = copy.deepcopy(self.cfg.get('webui') or {})
        self.cfg = cfg
        self.cfgs[self.vendor] = cfg
        if not self._write_config_files():
            if not silent:
                messagebox.showerror('保存失败', '配置写入失败，请检查 config 目录权限。', parent=self)
            return False
        api_changed = old_api != (cfg.get('api') or {})
        webui_changed = old_webui != (cfg.get('webui') or {})
        if api_changed:
            self._restart_api()
        if webui_changed:
            self._restart_webui()
        if not silent:
            self.log_ui('配置已保存（%s 与共享设置已同步到 config/）' % VENDOR_NAMES[self.vendor], 'ok')
            self.var_footer.set('配置已保存 · %s' % bj_now().strftime('%H:%M:%S'))
        self._update_chips()
        return True

    def build_trae_config(self, cfg=None):
        """生成交给 trae_checkin.py 的 TRAE_CONFIG（只含非空字段）。"""
        import contextlib
        import io
        try:
            import trae_checkin as checkin
        except Exception:                                    # noqa: BLE001
            checkin = None
        cfg = cfg or self.cfgs['trae']
        payload = {}
        accounts = []
        for acc in cfg.get('accounts', []):
            if not acc.get('enabled', True):
                continue
            item = {}
            for key in ('refreshToken', 'accessToken', 'uid', 'name', 'deviceId',
                        'realDeviceId', 'checkinDeviceId', 'deviceKeyPem', 'devicePubPem',
                        'machineId'):
                value = str(acc.get(key) or '').strip()
                if value:
                    item[key] = value
            # 签到设备号必须互不相同：奖励按设备每天只发一次，共用号会被判 9095
            # 白签。统一交给 assign_distinct_checkin_devices 分配（见下方）。
            if item.get('refreshToken') or item.get('accessToken'):
                accounts.append(item)
        if accounts and checkin is not None:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    checkin.assign_distinct_checkin_devices(accounts)
            except Exception:                            # noqa: BLE001
                pass
        if accounts:
            payload['accounts'] = accounts
        device = {k: v for k, v in (cfg.get('device') or {}).items() if str(v or '').strip()}
        if device:
            payload['device'] = device
        push = {k: v for k, v in (cfg.get('push') or {}).items() if str(v or '').strip()}
        if push:
            payload['push'] = push
        return payload

    def build_workbuddy_config(self, cfg=None):
        """生成交给 workbuddy_checkin.py 的配置（国内 / 国际账号混用）。"""
        cfg = cfg or self.cfgs['workbuddy']
        payload = {}
        accounts = []
        for acc in cfg.get('accounts', []):
            if not acc.get('enabled', True):
                continue
            item = {}
            for key in ('accessToken', 'refreshToken', 'uid', 'uin', 'name', 'nickname',
                        'region', 'domain', 'source', 'client', 'enterpriseId'):
                value = str(acc.get(key) or '').strip()
                if value:
                    item[key] = value
            try:
                expires = int(acc.get('expiresAt') or 0)
            except Exception:
                expires = 0
            if expires:
                item['expiresAt'] = expires
            if item.get('accessToken') or item.get('refreshToken'):
                accounts.append(item)
        if accounts:
            payload['accounts'] = accounts
        push = {k: v for k, v in (cfg.get('push') or {}).items() if str(v or '').strip()}
        if push:
            payload['push'] = push
        return payload

    # ---------- 状态展示 ----------
    def enabled_accounts(self, vendor=None):
        vendor = vendor or self.vendor
        cfg = self.cfgs.get(vendor) or {}
        return [a for a in cfg.get('accounts', []) if a.get('enabled', True)]

    def _needs_device_sync(self):
        for acc in self.enabled_accounts():
            if not str(acc.get('realDeviceId') or acc.get('deviceId') or '').strip():
                return True
        return False

    def count_done(self, vendor=None):
        vendor = vendor or self.vendor
        state = read_state(vendor)
        done = state.get('done') or {}
        accounts = self.enabled_accounts(vendor)
        hit = sum(1 for a in accounts if acct_key(a) in done)
        return hit, len(accounts)

    def refresh_status(self):
        state = read_state(self.vendor)
        done = state.get('done') or {}
        cooldowns = state.get('cooldown') or {}
        rows = []
        show_tokens = bool(self.var_show_tokens.get())
        entries = list(enumerate(self.cfg.get('accounts', [])))
        region_filter = getattr(self, 'wb_region_filter', None)
        last_group = None
        if self.vendor == 'workbuddy':
            def _region_of(item):
                return item.get('region') or ('global' if 'ai' in str(
                    item.get('domain') or '').lower() else 'cn')
            want = region_filter.value if region_filter is not None else 'all'
            entries = [(i, a) for i, a in entries if want == 'all' or _region_of(a) == want]
            entries.sort(key=lambda pair: (0 if _region_of(pair[1]) == 'cn' else 1, pair[0]))
        for idx, acc in entries:
            key = acct_key(acc)
            rec = done.get(key)
            left = cooldown_left(cooldowns.get(key))
            live = (acc.get('credits')
                    if str(acc.get('creditsDate') or '') == today_str() else None)
            disabled = not acc.get('enabled', True)
            if disabled:
                status, kind, credits = '已停用', 'neutral', '-'
            elif rec:
                if self.vendor == 'workbuddy' and rec.get('status') == '未开放':
                    status, kind = '未开放', 'neutral'
                else:
                    status, kind = '已签到', 'ok'
                credits = self._fmt_credits(live if live is not None else rec.get('credits'))
            elif left > 0:
                status, kind = '冷却 %d 分' % ((left + 59) // 60), 'warn'
                credits = self._fmt_credits(live) if live is not None else '-'
            else:
                status, kind = '待签到', 'warn'
                credits = self._fmt_credits(live) if live is not None else '-'
            if self._credits_pending and not disabled:
                credits = '…'      # 正在拉新余额：先别显示旧缓存，避免数字闪一下再变
            name = str(acc.get('name') or '账号%d' % (idx + 1))
            uid = str(acc.get('uid') or '')
            token = str(acc.get('refreshToken') or '') or str(acc.get('accessToken') or '')
            shown = token if show_tokens else mask_token(token)
            group = None
            if self.vendor == 'workbuddy':
                region = acc.get('region') or ('global' if 'ai' in str(
                    acc.get('domain') or '').lower() else 'cn')
                region_label = '国际版' if region == 'global' else '国内版'
                if region_filter is not None and region_filter.value == 'all':
                    group = '国际版（WorkBuddy AI）' if region == 'global' else '国内版（WorkBuddy）'
                    if group == last_group:
                        group = None
                    else:
                        last_group = group
                domain = str(acc.get('domain') or (
                    'www.workbuddy.ai' if region == 'global' else 'www.workbuddy.cn'))
                if domain.startswith('www.'):
                    domain = domain[4:]
                meta = ['UID %s' % (uid or '-'), region_label, domain]
            else:
                device = str(acc.get('checkinDeviceId') or acc.get('realDeviceId')
                             or acc.get('deviceId') or '-')
                if len(device) > 18:
                    device = device[:8] + '…' + device[-4:]
                client = str(acc.get('client') or '自动')
                if not (acc.get('deviceKeyPem') and acc.get('devicePubPem')):
                    client += '（缺密钥）'
                meta = ['UID %s' % (uid or '-'), client, '设备 %s' % device]
            if show_tokens and shown:
                meta.append('Token %s' % shown)
            rows.append({
                'key': str(idx), 'name': name, 'sub': ' · '.join(meta),
                'status': status, 'status_kind': kind, 'credits': credits,
                'credits_label': '当前积分', 'disabled': disabled, 'group': group,
            })
        self.account_list.set_rows(rows)
        total = len(self.cfg.get('accounts', []))
        enabled = len(self.enabled_accounts())
        self.var_account_count.set('共 %d 个账号（启用 %d 个）' % (total, enabled))
        self._update_chips()

    @staticmethod
    def _fmt_credits(value):
        try:
            return '{:,.2f}'.format(float(value))
        except Exception:
            return str(value or '-')

    def _update_chips(self):
        done, total = self.count_done()
        if total == 0:
            self.var_chip_status.set('尚未配置账号')
        else:
            self.var_chip_status.set('今日 %d/%d 已签到' % (done, total))
        hhmm = parse_hhmm(str(self.var_time.get()), DEFAULT_SIGN_HHMM)
        now = bj_now()
        target = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
            prefix = '明天'
        else:
            prefix = '今天'
        text = '下次自动：%s %02d:%02d' % (prefix, target.hour, target.minute)
        retry_at = self.retry_state[self.vendor]['at']
        if retry_at:
            text += ' · 补签 %s' % retry_at.strftime('%H:%M')
        self.var_chip_next.set(text)
        if self.vendor == 'trae':
            missing = sum(1 for a in self.enabled_accounts()
                          if not str(a.get('realDeviceId') or a.get('deviceId') or '').strip())
            self.var_footer_right.set(
                '注意：%d 个账号缺少设备号，请点「读取本机账号」同步' % missing
                if missing else '')
        else:
            self.var_footer_right.set('')

    # ---------- 账号操作 ----------
    def _next_default_name(self):
        used = {str(a.get('name') or '') for a in self.cfg.get('accounts', [])}
        i = len(self.cfg.get('accounts', [])) + 1
        while ('账号%d' % i) in used:
            i += 1
        return '账号%d' % i

    def _after_accounts_changed(self, log_text=None):
        self.save_config(silent=True)
        self.refresh_status()
        if log_text:
            self.log_ui(log_text, 'ok')
        done, total = self.count_done()
        if total and done < total and self.cfg.get('lastAutoDate') == today_str():
            self.var_footer.set('有账号今天还没签到，可点「立即签到」补上')
        self._update_chips()

    # ---------- 切换客户端账号（冷切换） ----------
    def switch_to_selected(self):
        key = self.account_list.get_selected()
        if key is None:
            messagebox.showinfo('切换账号', '请先在列表里选中要切换到的账号。', parent=self)
            return
        if self.switching:
            messagebox.showinfo('正在切换', '上一次切换还没结束，请稍候…', parent=self)
            return
        if self.running or self.web_running:
            messagebox.showwarning('有任务在进行', '请等签到 / 批量登录结束后再切换账号。',
                                   parent=self)
            return
        acc = self.cfg['accounts'][int(key)]
        name = str(acc.get('name') or acc.get('uid') or '目标账号')

        if self.vendor == 'workbuddy':
            if WB is None:
                messagebox.showerror('缺少模块', '同目录下找不到 workbuddy_client.py。', parent=self)
                return
            if not acc.get('accessToken'):
                messagebox.showwarning('缺少凭据', '该账号没有 accessToken，请先重新登录或读取本机账号。',
                                       parent=self)
                return
            target_region = acc.get('region') or ('global' if 'ai' in str(
                acc.get('domain') or '').lower() else 'cn')
            target_client = 'WorkBuddy AI（国际版）' if target_region == 'global' else 'WorkBuddy（国内版）'
            auth_path = ('~/.workbuddy-ai/auth/workbuddy-desktop-ai.info' if target_region == 'global'
                         else '~/.workbuddy/auth/workbuddy-desktop.info')
            if not messagebox.askyesno(
                    '切换 WorkBuddy 客户端账号',
                    '将把 %s 客户端切换到「%s」：\n\n'
                    '1) 仅结束正在运行的 %s 进程\n'
                    '2) 备份当前登录态后写入 %s（按原格式重新加密）\n'
                    '3) 重新拉起该版本客户端并校验 uid\n\n'
                    '另一版本客户端与聊天记录都不受影响；未保存的任务/输入请先处理。继续吗？' % (
                        target_client, name, target_client, auth_path),
                    parent=self):
                return
            self.switching = True
            self.btn_switch.configure(state='disabled', text='切换中…')
            self.log_ui('', 'dim')
            self.log_ui('▶ 开始切换 WorkBuddy 客户端到「%s」' % name, 'head')
            threading.Thread(
                target=self._switch_worker,
                args=(dict(acc), name, 'workbuddy'),
                kwargs={'others': [dict(a) for a in self.cfg.get('accounts', [])]},
                daemon=True).start()
            return

        if SWITCH is None:
            messagebox.showerror('缺少模块', '同目录下找不到 trae_switch.py / trae_km.py。',
                                 parent=self)
            return
        if not acc.get('refreshToken'):
            messagebox.showwarning('缺少凭据', '该账号没有 refreshToken，请先重新登录。',
                                   parent=self)
            return
        if not messagebox.askyesno(
                '切换客户端账号',
                '将把 Trae 客户端切换到「%s」：\n\n'
                '1) 自动结束正在运行的 Trae 进程\n'
                '2) 备份当前登录态后写入目标账号（storage.json）\n'
                '3) 重新拉起客户端，并核对是否真的落到了目标账号\n\n'
                '未保存的编辑器内容会丢失，请先保存。继续吗？' % name,
                parent=self):
            return
        self.switching = True
        self.btn_switch.configure(state='disabled', text='切换中…')
        self.log_ui('', 'dim')
        self.log_ui('▶ 开始切换客户端到「%s」' % name, 'head')
        threading.Thread(target=self._switch_worker, args=(dict(acc), name, 'trae'),
                         daemon=True).start()

    def _switch_worker(self, acc, name, vendor='trae', others=None):
        def log(text, level='dim'):
            self.msgq.put(('log', text))

        if vendor == 'workbuddy':
            try:
                res = WB.switch_to(acc, others=others or [], relaunch=True, log=log)
            except Exception as exc:                       # noqa: BLE001
                res = {'ok': False, 'message': '切换异常：%s' % exc}
                log('切换异常：%s' % exc, 'err')
            self.msgq.put(('switch_done', {'vendor': 'workbuddy', 'name': name, 'result': res}))
            return

        live, pair = {}, {}
        try:
            res = SWITCH.switch_to(acc, log=log)
        except Exception as exc:                           # noqa: BLE001
            res = {'ok': False, 'message': '切换异常：%s' % exc, 'outcome': 'error'}
            log('切换异常：%s' % exc, 'err')
        try:
            live = SWITCH.describe_live()
            pair = SWITCH.device_pair(device_id=str(acc.get('realDeviceId')
                                                    or acc.get('deviceId') or ''))
        except Exception:
            pass
        self.msgq.put(('switch_done', {'vendor': 'trae', 'name': name, 'result': res,
                                       'live': live, 'pair': pair}))

    def _on_switch_done(self, payload):
        self.switching = False
        self.btn_switch.configure(state='normal', text='切换到此账号')
        res = payload.get('result') or {}
        name = payload.get('name') or '账号'
        pair = payload.get('pair') or {}
        if payload.get('vendor') == 'workbuddy':
            if res.get('ok'):
                self.log_ui('✅ 切换完成：%s' % (res.get('message') or ''), 'ok')
                messagebox.showinfo('切换完成', res.get('message') or '已切换', parent=self)
            else:
                self.log_ui('❌ 切换失败：%s' % (res.get('message') or '未知原因'), 'err')
                messagebox.showwarning('切换失败', res.get('message') or '未知原因', parent=self)
            self.refresh_live_account()
            return
        if res.get('ok'):
            try:
                import trae_checkin as checkin
            except Exception:                               # noqa: BLE001
                checkin = None
            for item in self.cfg.get('accounts', []):
                if str(item.get('name') or '') == name:
                    if pair.get('privateKeyPem'):
                        item['deviceKeyPem'] = pair['privateKeyPem']
                    if pair.get('publicKeyPem'):
                        item['devicePubPem'] = pair['publicKeyPem']
                    if pair.get('machineId') and not item.get('machineId'):
                        item['machineId'] = pair['machineId']
                    # 客户端已切到这个号：签到设备号随之变化，旧冷却必须立即解除
                    if checkin is not None:
                        try:
                            owned = checkin.account_real_device_ids(item)
                            used = {str(o.get('checkinDeviceId') or '').strip()
                                    for o in self.cfg.get('accounts', [])
                                    if o is not item and o.get('enabled', True)}
                            # 别的账号已占用的号不能给这个号，否则当天必被判 9095
                            pick = next((d for d in owned if d not in used), '')
                            if pick:
                                item['checkinDeviceId'] = pick
                            checkin.clear_cooldown(acct_key(item))
                        except Exception:                   # noqa: BLE001
                            pass
            self._after_accounts_changed()
            self.log_ui('✅ 切换完成：%s' % (res.get('message') or ''), 'ok')
            self.log_ui('已按客户端当前登录态更新签到设备号并解除冷却，可直接签到', 'dim')
            messagebox.showinfo('切换完成', res.get('message') or '已切换', parent=self)
        else:
            self.log_ui('❌ 切换失败：%s' % (res.get('message') or '未知原因'), 'err')
            messagebox.showwarning('切换失败', res.get('message') or '未知原因', parent=self)
        self.refresh_live_account()

    def _auto_bind_accounts(self):
        """启动时给缺绑定/缺设备密钥的账号补全（只补空缺，不覆盖已有值）。"""
        changed = 0
        try:
            import contextlib
            import io
            import trae_checkin as checkin
        except Exception:                                   # noqa: BLE001
            checkin = None
        used = set()
        for acc in self.cfg.get('accounts', []):
            # 签到设备号：必须是客户端真实注册号。网页登录自造的号能续期但会被判 9074，
            # 所以这里把「本机登录着该号的客户端注册号」单独记进 checkinDeviceId。
            if checkin is not None:
                try:
                    with contextlib.redirect_stdout(io.StringIO()):
                        owned = checkin.account_real_device_ids(acc)
                    cur = str(acc.get('checkinDeviceId') or '').strip()
                    # 本机客户端只有一个设备号，多个账号会被绑成同一个；而签到奖励
                    # 按设备每天只发一次，共用的第二个号只会收到 9095 白签。已被占用
                    # 的号不再套给这个账号；没有本机注册号的账号（网页登录加的）改用
                    # 专属签到号，绝不复用本机ID。
                    pick = cur if (cur and cur not in used) else next(
                        (d for d in owned if d not in used), '')
                    if not pick:
                        did, src = checkin.checkin_device_id(
                            acc, acc.get('deviceId', ''), want_source=True, quiet=True)
                        if src == '专属签到号':
                            pick = did
                    if pick and pick != cur:
                        acc['checkinDeviceId'] = pick
                        changed += 1
                        # 新设备号跟旧冷却无关，解冻让本轮补签直接用它
                        try:
                            checkin.clear_cooldown(acct_key(acc))
                        except Exception:                # noqa: BLE001
                            pass
                    if pick:
                        used.add(pick)
                except Exception:                        # noqa: BLE001
                    pass
            if SWITCH is None:
                continue
            if acc.get('deviceKeyPem') and acc.get('devicePubPem') and acc.get('client'):
                continue
            info = SWITCH.auto_bind(acc)
            if not info:
                continue
            for key in ('client', 'deviceKeyPem', 'devicePubPem', 'machineId', 'realDeviceId'):
                if info.get(key) and not acc.get(key):
                    acc[key] = info[key]
            if info.get('realDeviceId') and not (acc.get('deviceKeyPem') and acc.get('devicePubPem')):
                # 只有账号自己没有设备密钥（即没绑定任何签发身份）时，才把续期身份指向客户端；
                # 网页登录自造过身份的账号必须保留它自己的密钥，否则续期会 10101。
                acc['deviceId'] = info['realDeviceId']
            changed += 1
        if changed:
            self.save_config(silent=True)
            self.refresh_status()
            self.log_ui('已为 %d 个账号补全客户端绑定与设备密钥' % changed, 'dim')

    def refresh_live_account(self):
        """在账号列表底部显示客户端当前登录的是哪个号。"""
        if self.vendor == 'workbuddy':
            if WB is None:
                self.var_live_account.set('')
                return
            try:
                infos = WB.describe_live()
            except Exception:
                return
            parts = []
            for region, label in (('cn', '国内'), ('global', '国际')):
                info = infos.get(region) or {}
                if info.get('loggedIn'):
                    who = info.get('nickname') or info.get('uin') or info.get('uid') or '-'
                    parts.append('%s %s' % (label, who))
            self.var_live_account.set('客户端当前：' + (
                ' / '.join(parts) if parts else '未登录'))
            return
        if SWITCH is None:
            return
        try:
            info = SWITCH.describe_live()
        except Exception:
            return
        if info.get('loggedIn'):
            self.var_live_account.set('客户端当前：%s（UID %s）'
                                      % (info.get('username') or '-', info.get('uid') or '-'))
        else:
            self.var_live_account.set('客户端当前：未登录')

    def _build_row_menu(self):
        t = self.t
        self.row_menu = tk.Menu(self, tearoff=0, bg=t['panel'], fg=t['fg'],
                                activebackground=t['sel'], activeforeground=t['fg'],
                                bd=0, relief='flat', activeborderwidth=0)
        for label, action in (('重命名备注', self.rename_account),
                              ('编辑凭据…', self.edit_account),
                              ('切换到此账号', self.switch_to_selected),
                              ('启用 / 停用', self.toggle_account),
                              ('复制 UID', self.copy_uid),
                              ('刷新列表', self.refresh_list),
                              (None, None),
                              ('删除账号', self.delete_account)):
            if label is None:
                self.row_menu.add_separator()
            else:
                self.row_menu.add_command(label=label, command=action)

    def _on_account_context(self, event, key):
        try:
            self.row_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.row_menu.grab_release()

    def _selected_account(self, action='操作'):
        key = self.account_list.get_selected()
        if key is None:
            messagebox.showinfo(action, '请先在列表里选中一个账号。', parent=self)
            return None, None
        idx = int(key)
        return idx, self.cfg['accounts'][idx]

    def rename_account(self):
        idx, acc = self._selected_account('重命名')
        if acc is None:
            return
        old = str(acc.get('name') or acc.get('uid') or '账号%d' % (idx + 1))
        new = PromptDialog.ask(self, '重命名备注', '新的备注名（只影响面板显示）：',
                               initial=old)
        if new is None:
            return
        new = new.strip()
        if not new or new == old:
            return
        acc['name'] = new
        self._after_accounts_changed('已重命名为：%s' % new)

    def copy_uid(self):
        idx, acc = self._selected_account('复制 UID')
        if acc is None:
            return
        uid = str(acc.get('uid') or '').strip()
        if not uid:
            messagebox.showinfo('复制 UID', '该账号没有 UID，请先同步一次登录态。', parent=self)
            return
        self.clipboard_clear()
        self.clipboard_append(uid)
        self.var_footer.set('已复制 UID：%s' % uid)

    def add_account(self):
        if self.vendor == 'workbuddy':
            choice = WorkBuddyAddDialog(self).result
            if choice == 'local':
                self.extract_accounts(False)
            elif choice == 'manual':
                dlg = WorkBuddyAccountDialog(self, None, self._next_default_name())
                if dlg.result:
                    self.cfg.setdefault('accounts', []).append(dlg.result)
                    self._after_accounts_changed('已添加 WorkBuddy 账号：%s' % dlg.result.get('name'))
            elif choice == 'web_cn':
                self.login_from_browser_workbuddy('cn')
            elif choice == 'web_global':
                self.login_from_browser_workbuddy('global')
            return
        choice = AddAccountDialog(self).result
        if choice == 'manual':
            dlg = AccountDialog(self, None, self._next_default_name())
            if dlg.result:
                self.cfg.setdefault('accounts', []).append(dlg.result)
                self._after_accounts_changed('已添加账号：%s' % dlg.result.get('name'))
        elif choice == 'web':
            self.login_from_browser()

    def login_from_browser(self):
        """打开官网授权页登录一个号，成功后自动入库。"""
        if WEB is None:
            messagebox.showerror('缺少模块', '同目录下找不到 trae_weblogin.py，无法浏览器登录。',
                                 parent=self)
            return
        if self.web_running:
            messagebox.showinfo('正在进行', '上一次浏览器登录还没结束，请稍候…', parent=self)
            return
        name = PromptDialog.ask(
            self, '从浏览器获取', '给这个账号起个备注名（留空则自动用登录账号的昵称）：',
            hint='留空时授权完成后自动使用云端昵称。')
        if name is None:                       # 点了取消
            return
        name = name.strip()
        self.web_running = True
        self.web_stop.clear()
        self._web_url = ''
        self.web_dialog = WebAuthDialog(self, on_cancel=self.cancel_web_login,
                                        on_reopen=self.reopen_auth_url)
        self.var_chip_status.set('等待浏览器授权…')
        self.log_ui('', 'dim')
        self.log_ui('▶ 打开浏览器登录%s，用手机号 + 验证码完成授权'
                    % ('「%s」' % name if name else ''), 'head')
        threading.Thread(target=self._web_login_worker, args=(name, 300),
                         daemon=True).start()

    def reopen_auth_url(self):
        if not self._web_url:
            return
        import webbrowser
        webbrowser.open(self._web_url)

    def cancel_web_login(self):
        if not self.web_running:
            if self.web_dialog:
                self.web_dialog.close()
                self.web_dialog = None
            return
        self.web_stop.set()
        if self.web_dialog:
            self.web_dialog.set_status('正在取消授权…', 'warn')
        self.log_ui('已取消本次授权', 'warn')

    def _web_login_worker(self, name, timeout):
        def log(text, level='dim'):
            self.msgq.put(('log', text))

        def on_url(url):
            self.msgq.put(('web_url', url))

        try:
            res = WEB.web_login(name=name, timeout=timeout, log=log,
                                stop=self.web_stop, on_url=on_url)
        except Exception as exc:                            # noqa: BLE001
            res = {'ok': False, 'error': '登录异常：%s' % exc, 'account': None}
        self.msgq.put(('web_login_done', {'name': name, 'result': res}))

    def _on_web_login_done(self, payload):
        self.web_running = False
        if self.web_dialog:
            self.web_dialog.close()
            self.web_dialog = None
        res = payload.get('result') or {}
        name = str(payload.get('name') or '')
        if res.get('ok') and res.get('account'):
            acc = res['account']
            self._merge_account(acc)
            shown = acc.get('name') or acc.get('username') or name or acc.get('uid')
            self.var_footer.set('已添加账号 · %s' % shown)
            self.log_ui('✅ 授权完成，已添加账号：%s' % shown, 'ok')
            return
        err = res.get('error') or '未知原因'
        if err == '已取消':
            self.var_footer.set('已取消浏览器登录')
            return
        self.log_ui('❌ 浏览器登录失败：%s' % err, 'err')
        self.var_footer.set('浏览器登录失败')
        messagebox.showwarning('登录失败', err, parent=self)

    def login_from_browser_workbuddy(self, region):
        """WorkBuddy 浏览器授权登录（国内版 / 国际版）。"""
        if WB is None:
            messagebox.showerror('缺少模块', '同目录下找不到 workbuddy_client.py。', parent=self)
            return
        if self.web_running:
            messagebox.showinfo('正在进行', '上一次浏览器登录还没结束，请稍候…', parent=self)
            return
        label = '国际版（WorkBuddy AI）' if region == 'global' else '国内版（WorkBuddy）'
        name = PromptDialog.ask(
            self, '浏览器授权登录', '给这个 WorkBuddy 账号起个备注名（留空则自动用昵称）：',
            hint='留空时授权完成后自动使用云端昵称。')
        if name is None:
            return
        name = name.strip()
        self.web_running = True
        self.web_stop.clear()
        self._web_url = ''
        self.web_dialog = WebAuthDialog(self, on_cancel=self.cancel_web_login,
                                        on_reopen=self.reopen_auth_url, product='WorkBuddy')
        self.var_chip_status.set('等待浏览器授权…')
        self.log_ui('', 'dim')
        self.log_ui('▶ 打开浏览器登录 WorkBuddy %s%s' % (
            label, '「%s」' % name if name else ''), 'head')
        threading.Thread(target=self._wb_web_login_worker,
                         args=(region, name, 300), daemon=True).start()

    def _wb_web_login_worker(self, region, name, timeout):
        def log(text, level='dim'):
            self.msgq.put(('log', text))
        try:
            session = WB.oauth_start(region)
            self.msgq.put(('web_url', session.get('auth_url') or ''))
            log('已生成授权链接，请在浏览器完成登录', 'dim')
            try:
                import webbrowser
                if session.get('auth_url'):
                    webbrowser.open(session['auth_url'])
            except Exception:
                pass
            start = time.time()
            res = {'ok': False, 'error': '授权超时，请重试', 'account': None}
            while not self.web_stop.is_set() and time.time() - start < timeout:
                poll = WB.oauth_poll(session)
                if poll.get('done'):
                    if poll.get('account'):
                        acc = poll['account']
                        if name:
                            acc['name'] = name
                        res = {'ok': True, 'account': acc}
                    else:
                        res = {'ok': False, 'error': poll.get('error') or '登录未返回账号', 'account': None}
                    break
                time.sleep(2)
            if self.web_stop.is_set():
                res = {'ok': False, 'error': '已取消', 'account': None}
        except Exception as exc:                            # noqa: BLE001
            res = {'ok': False, 'error': '登录异常：%s' % exc, 'account': None}
        self.msgq.put(('wb_web_login_done', {'name': name, 'result': res}))

    def _on_wb_web_login_done(self, payload):
        self.web_running = False
        if self.web_dialog:
            self.web_dialog.close()
            self.web_dialog = None
        res = payload.get('result') or {}
        name = str(payload.get('name') or '')
        if res.get('ok') and res.get('account'):
            acc = res['account']
            if name:
                acc['name'] = name
            self._merge_wb_account(acc)
            shown = acc.get('name') or acc.get('nickname') or name or acc.get('uid')
            self.var_footer.set('已添加 WorkBuddy 账号 · %s' % shown)
            self.log_ui('✅ 授权完成，已添加 WorkBuddy 账号：%s' % shown, 'ok')
            return
        err = res.get('error') or '未知原因'
        if err == '已取消':
            self.var_footer.set('已取消浏览器登录')
            return
        self.log_ui('❌ WorkBuddy 浏览器登录失败：%s' % err, 'err')
        self.var_footer.set('WorkBuddy 浏览器登录失败')
        messagebox.showwarning('登录失败', err, parent=self)

    def _merge_wb_account(self, account):
        """把 WorkBuddy 新账号并入配置：同区域 + 同 uid 视为同一个号，更新凭据与元数据。"""
        acc = dict(account or {})
        if not (acc.get('accessToken') or acc.get('refreshToken')):
            return False
        if not str(acc.get('name') or '').strip():
            acc['name'] = str(acc.get('nickname') or acc.get('uid') or 'WorkBuddy').strip()
        acc.setdefault('region', 'global' if 'ai' in str(acc.get('domain') or '').lower() else 'cn')
        accounts = self.cfg.setdefault('accounts', [])
        uid = str(acc.get('uid') or '')
        acc_region = acc.get('region') or ('global' if 'ai' in str(
            acc.get('domain') or '').lower() else 'cn')
        target = None
        for item in accounts:
            item_region = item.get('region') or ('global' if 'ai' in str(
                item.get('domain') or '').lower() else 'cn')
            if uid and str(item.get('uid') or '') == uid and item_region == acc_region:
                target = item
                break
        if target is None:
            acc['enabled'] = bool(acc.get('enabled', True))
            accounts.append(acc)
            text = '已新增 WorkBuddy 账号：%s' % (acc.get('name') or acc.get('uid'))
        else:
            for key in ('accessToken', 'refreshToken', 'expiresAt', 'domain', 'region',
                        'uin', 'nickname', 'enterpriseId', 'accountMeta', 'authMeta',
                        'encryptedFields', 'source', 'client'):
                if acc.get(key) not in (None, '', {}):
                    target[key] = acc[key]
            if not str(target.get('name') or '').strip():
                target['name'] = acc.get('name')
            text = '已更新 WorkBuddy 账号：%s' % (target.get('name') or target.get('uid'))
        self._after_accounts_changed(text)
        return True

    def _merge_account(self, account):
        """把新登录/导入的账号并入配置：同 uid 或同 token 视为同一个号，只更新凭据。"""
        acc = dict(account or {})
        if not acc.get('refreshToken'):
            return False
        if not str(acc.get('name') or '').strip():
            acc['name'] = (str(acc.get('username') or '').strip()
                           or str(acc.get('uid') or '').strip() or '未命名账号')
        accounts = self.cfg.setdefault('accounts', [])
        uid = str(acc.get('uid') or '')
        token_key = str(acc.get('refreshToken') or '')[:24]
        target = None
        for item in accounts:
            if uid and str(item.get('uid') or '') == uid:
                target = item
                break
            if token_key and str(item.get('refreshToken') or '')[:24] == token_key:
                target = item
                break
        if target is None:
            accounts.append(acc)
            text = '已新增账号：%s' % (acc.get('name') or acc.get('uid'))
        else:
            for key in ('refreshToken', 'accessToken', 'deviceId', 'realDeviceId',
                        'deviceKeyPem', 'devicePubPem', 'machineId', 'oauthDevice',
                        'source', 'username'):
                if acc.get(key):
                    target[key] = acc[key]
            if not str(target.get('name') or '').strip():
                target['name'] = acc.get('name')
            text = '已更新账号：%s' % (target.get('name') or target.get('uid'))
        self._after_accounts_changed(text)
        return True

    def edit_account(self):
        key = self.account_list.get_selected()
        if key is None:
            messagebox.showinfo('编辑账号', '请先在列表里选中一个账号。', parent=self)
            return
        idx = int(key)
        if self.vendor == 'workbuddy':
            dlg = WorkBuddyAccountDialog(self, self.cfg['accounts'][idx], self._next_default_name())
        else:
            dlg = AccountDialog(self, self.cfg['accounts'][idx], self._next_default_name())
        if not dlg.result:
            return
        self.cfg['accounts'][idx] = dlg.result
        self._after_accounts_changed('已更新账号：%s' % dlg.result.get('name'))

    def delete_account(self):
        key = self.account_list.get_selected()
        if key is None:
            messagebox.showinfo('删除账号', '请先在列表里选中一个账号。', parent=self)
            return
        idx = int(key)
        acc = self.cfg['accounts'][idx]
        if not messagebox.askyesno(
                '删除账号', '确定删除「%s」吗？' % (acc.get('name') or '账号%d' % (idx + 1)),
                parent=self):
            return
        self.cfg['accounts'].pop(idx)
        self._after_accounts_changed('已删除账号')

    def toggle_account(self):
        key = self.account_list.get_selected()
        if key is None:
            messagebox.showinfo('启用/停用', '请先在列表里选中一个账号。', parent=self)
            return
        idx = int(key)
        acc = self.cfg['accounts'][idx]
        acc['enabled'] = not acc.get('enabled', True)
        self._after_accounts_changed('%s已%s' % (
            acc.get('name') or '账号%d' % (idx + 1), '启用' if acc['enabled'] else '停用'))

    # ---------- 本机凭据读取 ----------
    def extract_accounts(self, auto=False):
        if self.extracting:
            return
        if self.vendor == 'workbuddy':
            if WB is None:
                self.log_ui('找不到 workbuddy_client.py，无法读取 WorkBuddy 账号', 'err')
                if not auto:
                    messagebox.showerror('缺少模块', '同目录下找不到 workbuddy_client.py。', parent=self)
                return
            self.extracting = True
            self.log_ui('正在读取本机 WorkBuddy（国内版 / 国际版）登录态…', 'head')

            def work_wb():
                try:
                    accounts, errors = WB.read_local_accounts()
                    self.msgq.put(('extract_accounts', {
                        'vendor': 'workbuddy', 'auto': auto, 'ok': bool(accounts),
                        'accounts': accounts, 'code': 0, 'err': '；'.join(errors)}))
                except Exception as e:                       # noqa: BLE001
                    self.msgq.put(('extract_accounts', {
                        'vendor': 'workbuddy', 'auto': auto, 'ok': False,
                        'accounts': [], 'code': -1, 'err': str(e)}))
            threading.Thread(target=work_wb, daemon=True).start()
            return

        if not os.path.isfile(TOKEN_SCRIPT):
            self.log_ui('找不到 trae_get_token.py，无法读取本机账号', 'err')
            if not auto:
                messagebox.showerror('缺少脚本', '同目录下找不到 trae_get_token.py。', parent=self)
            return
        self.extracting = True
        self.log_ui('正在读取本机 Trae 客户端登录态…', 'head')

        def work():
            try:
                p = subprocess.run([sys.executable, TOKEN_SCRIPT, '--accounts'],
                                   cwd=HERE, capture_output=True, timeout=120,
                                   creationflags=CREATE_NO_WINDOW)
                out = p.stdout.decode('utf-8', 'replace')
                err = p.stderr.decode('utf-8', 'replace')
                accounts = self.parse_accounts_output(out)
                self.msgq.put(('extract_accounts', {
                    'vendor': 'trae', 'auto': auto, 'ok': bool(accounts), 'accounts': accounts,
                    'code': p.returncode, 'err': err.strip()}))
            except Exception as e:
                self.msgq.put(('extract_accounts', {
                    'vendor': 'trae', 'auto': auto, 'ok': False, 'accounts': [],
                    'code': -1, 'err': str(e)}))

        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def parse_accounts_output(out):
        for line in reversed(str(out or '').splitlines()):
            text = line.strip()
            if text.startswith('[') and text.endswith(']'):
                try:
                    data = json.loads(text)
                except Exception:
                    continue
                if isinstance(data, list):
                    return [a for a in data if isinstance(a, dict)
                            and (a.get('refreshToken') or a.get('accessToken'))]
        return []

    def _on_extract_accounts(self, result):
        try:
            self._apply_extract_accounts(result)
        finally:
            self._resume_pending_run()

    def _resume_pending_run(self):
        pending = self._pending_run
        if not pending or self.running:
            return
        self._pending_run = None
        reason, interactive = pending
        self.after(150, lambda: self.start_run(reason, interactive, sync=False))

    def _apply_extract_accounts(self, result):
        self.extracting = False
        if result.get('vendor') == 'workbuddy':
            self._apply_extract_wb_accounts(result)
            return
        if not result.get('ok'):
            msg = (result.get('err') or '').strip().splitlines()
            msg = msg[0][:160] if msg else '没有读到可用账号'
            self.log_ui('读取本机账号失败：%s' % msg, 'err')
            self.log_ui('请先打开 Trae 客户端并登录，再点「读取本机账号」。', 'dim')
            if not result.get('auto'):
                messagebox.showwarning('读取失败', msg + '\n\n请先在 Trae 客户端登录后再试。',
                                       parent=self)
            return
        accounts = result['accounts']
        self.log_ui('读取到 %d 个账号' % len(accounts), 'ok')
        if not self.cfg.get('accounts'):
            mode = 'replace'
        elif result.get('auto'):
            mode = 'append'
        else:
            answer = messagebox.askyesnocancel(
                '读取到 %d 个账号' % len(accounts),
                '要把这些账号追加到现有列表吗？\n\n'
                '「是」= 追加（相同的自动去重）\n'
                '「否」= 替换整个账号列表\n'
                '「取消」= 不导入', parent=self)
            if answer is None:
                self.log_ui('已取消导入', 'dim')
                return
            mode = 'append' if answer else 'replace'

        if mode == 'replace':
            new_accounts = []
        else:
            new_accounts = [dict(a) for a in self.cfg.get('accounts', [])]
        by_key = {acct_key(a): a for a in new_accounts}
        by_token = {str(a.get('refreshToken') or '')[:24]: a
                    for a in new_accounts if a.get('refreshToken')}
        added = updated = 0
        for raw in accounts:
            acc = dict(raw)
            acc['enabled'] = True
            if not acc.get('uid') and acc.get('accessToken'):
                acc['uid'] = jwt_uid(acc['accessToken'])
            if not acc.get('name'):
                acc['name'] = acc.get('uid') or ('账号%d' % (len(new_accounts) + 1))
            key = acct_key(acc)
            token_key = str(acc.get('refreshToken') or '')[:24]
            target = by_key.get(key) or (by_token.get(token_key) if token_key else None)
            if target is not None:
                # 已存在：补全/纠正设备号与更新的凭据
                did = str(acc.get('realDeviceId') or acc.get('deviceId') or '').strip()
                old_did = str(target.get('realDeviceId') or target.get('deviceId') or '').strip()
                changed = False
                if did and did != old_did:
                    if target.get('deviceKeyPem') and target.get('devicePubPem'):
                        # 账号已绑定自己的签发身份（如网页登录自造密钥），token 就是那套签的：
                        # 改 realDeviceId 会让续期 10101，所以客户端真号只记成「签到设备号」。
                        if str(target.get('checkinDeviceId') or '') != did:
                            target['checkinDeviceId'] = did
                            changed = True
                    else:
                        target['realDeviceId'] = did
                        changed = True
                new_at = str(acc.get('accessToken') or '').strip()
                old_at = str(target.get('accessToken') or '').strip()
                if new_at and new_at != old_at and (
                        not old_at or jwt_exp(new_at) > jwt_exp(old_at)):
                    target['accessToken'] = new_at
                    if acc.get('refreshToken'):
                        target['refreshToken'] = acc['refreshToken']
                    changed = True
                for field in ('uid', 'name'):
                    if not str(target.get(field) or '').strip() and acc.get(field):
                        target[field] = acc[field]
                        changed = True
                if changed:
                    updated += 1
                continue
            by_key[key] = acc
            if token_key:
                by_token[token_key] = acc
            new_accounts.append(acc)
            added += 1

        if mode == 'append' and added == 0 and updated == 0:
            self.log_ui('没有新账号可导入（都已存在，设备号也一致）', 'dim')
            return
        self.cfg['accounts'] = new_accounts
        if mode == 'append':
            text = '账号同步完成：新增 %d 个，更新设备信息 %d 个，当前共 %d 个' % (
                added, updated, len(new_accounts))
        else:
            text = '账号导入完成：替换为 %d 个账号' % len(new_accounts)
        self._after_accounts_changed(text)
        if mode == 'replace':
            self._auto_fill_device_hint(accounts)

    def _apply_extract_wb_accounts(self, result):
        if not result.get('ok'):
            msg = (result.get('err') or '').strip().splitlines()
            msg = msg[0][:200] if msg else '没有读到可用账号'
            self.log_ui('读取本机 WorkBuddy 账号失败：%s' % msg, 'err')
            self.log_ui('请先在 WorkBuddy / WorkBuddy AI 客户端登录，再点「读取本机账号」。', 'dim')
            if not result.get('auto'):
                messagebox.showwarning('读取失败', msg + '\n\n请先在 WorkBuddy 客户端登录后再试。',
                                       parent=self)
            return
        accounts = result.get('accounts') or []
        regions = {'cn': 0, 'global': 0}
        for acc in accounts:
            region = acc.get('region') or ('global' if 'ai' in str(acc.get('domain') or '').lower() else 'cn')
            regions[region] = regions.get(region, 0) + 1
        self.log_ui('读取到 %d 个 WorkBuddy 账号（国内版 %d · 国际版 %d）' % (
            len(accounts), regions.get('cn', 0), regions.get('global', 0)), 'ok')
        if not self.cfg.get('accounts'):
            mode = 'replace'
        elif result.get('auto'):
            mode = 'append'
        else:
            answer = messagebox.askyesnocancel(
                '读取到 %d 个 WorkBuddy 账号' % len(accounts),
                '要把这些账号追加到现有列表吗？\n\n'
                '「是」= 追加（相同的自动去重）\n'
                '「否」= 替换整个账号列表\n'
                '「取消」= 不导入', parent=self)
            if answer is None:
                self.log_ui('已取消导入', 'dim')
                return
            mode = 'append' if answer else 'replace'
        if mode == 'replace':
            new_accounts = []
        else:
            new_accounts = [dict(a) for a in self.cfg.get('accounts', [])]
        by_key = {acct_key(a): a for a in new_accounts}
        added = updated = 0
        for raw in accounts:
            acc = dict(raw)
            if not acc.get('enabled', True):
                acc['enabled'] = True
            if not acc.get('name'):
                acc['name'] = acc.get('nickname') or acc.get('uid') or 'WorkBuddy'
            key = acct_key(acc)
            target = by_key.get(key)
            if target is not None:
                changed = False
                for field in ('accessToken', 'refreshToken', 'expiresAt', 'domain', 'region',
                              'uin', 'nickname', 'enterpriseId', 'accountMeta', 'authMeta',
                              'encryptedFields', 'source', 'client', 'clientFile'):
                    if acc.get(field) not in (None, '', {}):
                        if target.get(field) != acc.get(field):
                            target[field] = acc[field]
                            changed = True
                if not str(target.get('name') or '').strip() and acc.get('name'):
                    target['name'] = acc['name']
                    changed = True
                if changed:
                    updated += 1
                continue
            by_key[key] = acc
            new_accounts.append(acc)
            added += 1
        if mode == 'append' and added == 0 and updated == 0:
            self.log_ui('WorkBuddy 账号没有变化（都已存在且为最新）', 'dim')
            return
        self.cfg['accounts'] = new_accounts
        if mode == 'append':
            text = 'WorkBuddy 账号同步完成：新增 %d 个，更新 %d 个，当前共 %d 个' % (
                added, updated, len(new_accounts))
        else:
            text = 'WorkBuddy 账号导入完成：替换为 %d 个账号' % len(new_accounts)
        self._after_accounts_changed(text)

    def _auto_fill_device_hint(self, accounts):
        if any(a.get('realDeviceId') for a in accounts):
            self.log_ui('已随账号带上客户端真实设备号', 'dim')
        else:
            self.log_ui('提示：账号里没有设备号，签到可能被拒成 9074；'
                        '请确认 Trae 客户端已登录后再读取一次。', 'warn')

    def extract_keys(self):
        if self.extracting:
            return
        if not os.path.isfile(TOKEN_SCRIPT):
            messagebox.showerror('缺少脚本', '同目录下找不到 trae_get_token.py。', parent=self)
            return
        self.extracting = True
        self.log_ui('正在读取本机设备密钥…', 'head')

        def work():
            try:
                p = subprocess.run([sys.executable, TOKEN_SCRIPT, '--export-keys'],
                                   cwd=HERE, capture_output=True, timeout=120,
                                   creationflags=CREATE_NO_WINDOW)
                out = p.stdout.decode('utf-8', 'replace')
                err = p.stderr.decode('utf-8', 'replace')
                self.msgq.put(('extract_keys', {
                    'ok': p.returncode == 0, 'out': out, 'err': err.strip()}))
            except Exception as e:
                self.msgq.put(('extract_keys', {'ok': False, 'out': '', 'err': str(e)}))

        threading.Thread(target=work, daemon=True).start()

    def _on_extract_keys(self, result):
        self.extracting = False
        if not result.get('ok'):
            msg = (result.get('err') or result.get('out') or '读取失败').strip().splitlines()
            msg = msg[0][:160] if msg else '读取失败'
            self.log_ui('读取设备密钥失败：%s' % msg, 'err')
            messagebox.showwarning('读取失败', msg + '\n\n请先在 Trae 客户端登录后再试。',
                                   parent=self)
            return
        values = {}
        for line in str(result.get('out') or '').splitlines():
            if '=' not in line:
                continue
            name, _, value = line.partition('=')
            name = name.strip()
            if name in ('TRAE_DEVICE_ID', 'TRAE_MACHINE_ID',
                        'TRAE_DEVICE_KEY_PEM', 'TRAE_DEVICE_PUB_PEM'):
                values[name] = value.strip().replace('\\n', '\n')
        if not values:
            self.log_ui('没有解析到设备字段，请确认 Trae 客户端已登录', 'warn')
            return
        text_set(self.txt_dev_key, values.get('TRAE_DEVICE_KEY_PEM', ''))
        text_set(self.txt_dev_pub, values.get('TRAE_DEVICE_PUB_PEM', ''))
        self.var_dev_did.set(values.get('TRAE_DEVICE_ID', ''))
        self.var_dev_mid.set(values.get('TRAE_MACHINE_ID', ''))
        self.save_config(silent=True)
        self.log_ui('设备密钥已读取并保存（%d 项）' % len(values), 'ok')

    # ---------- 导入 / 导出 ----------
    def export_config(self):
        if not self.save_config(silent=True):
            return
        path = filedialog.asksaveasfilename(
            parent=self, title='导出配置', defaultextension='.json',
            initialfile='%s_config.json' % self.vendor,
            filetypes=[('JSON 文件', '*.json'), ('所有文件', '*.*')])
        if not path:
            return
        try:
            secure_store.save_config_file(path, self.cfg)
            self.log_ui('配置已导出：%s' % path, 'ok')
        except Exception as e:
            messagebox.showerror('导出失败', str(e), parent=self)

    def import_config(self):
        path = filedialog.askopenfilename(
            parent=self, title='导入配置',
            filetypes=[('JSON 文件', '*.json'), ('所有文件', '*.*')])
        if not path:
            return
        data = read_json(path, None)
        if data is None:
            messagebox.showerror('导入失败', '文件不是合法 JSON。', parent=self)
            return
        if isinstance(data, dict):
            data = secure_store.unprotect_obj(data)
        if isinstance(data, list):
            data = {'accounts': data}
        if not isinstance(data, dict):
            messagebox.showerror('导入失败', '配置内容不是对象或数组。', parent=self)
            return
        if not messagebox.askyesno(
                '导入配置',
                '将用文件内容覆盖当前配置（账号、设备、推送、定时、主题）。\n确定导入吗？',
                parent=self):
            return
        accounts = []
        for raw in (data.get('accounts') or []):
            if isinstance(raw, dict) and (raw.get('refreshToken') or raw.get('accessToken')):
                acc = dict(raw)
                acc['enabled'] = bool(acc.get('enabled', True))
                if not acc.get('uid') and acc.get('accessToken'):
                    acc['uid'] = jwt_uid(acc['accessToken'])
                if self.vendor == 'workbuddy' and not acc.get('region'):
                    acc['region'] = ('global' if 'ai' in str(acc.get('domain') or '').lower()
                                     else 'cn')
                accounts.append(acc)
        base = CONFIG_DEFAULTS if self.vendor == 'trae' else WORKBUDDY_CONFIG_DEFAULTS
        merged = {
            'version': 1,
            'accounts': accounts,
            'device': dict(base.get('device') or {}),
            'push': dict(base['push']),
            'schedule': dict(base['schedule']),
            'api': dict(base['api']),
            'ui': dict(base['ui']),
            'lastAutoDate': '',
        }
        for section in ('device', 'push', 'schedule', 'api', 'ui'):
            if isinstance(data.get(section), dict):
                merged[section].update(data[section])
        self.cfg = merged
        self.cfgs[self.vendor] = merged
        self.theme_name = str((merged.get('ui') or {}).get('theme') or 'light')
        if self.theme_name not in THEMES:
            self.theme_name = 'light'
        self._apply_config_to_widgets()
        self.apply_theme(self.theme_name, save=False)
        self.save_config(silent=True)
        self.refresh_status()
        self.log_ui('配置已导入：%d 个账号' % len(accounts), 'ok')

    def open_config_dir(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            os.startfile(CONFIG_DIR)   # 仅 Windows 面板
        except Exception as e:
            messagebox.showerror('打开失败', str(e), parent=self)

    def open_log_dir(self):
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            os.startfile(LOG_DIR)
        except Exception as e:
            messagebox.showerror('打开失败', str(e), parent=self)

    # ---------- 开机自启 ----------
    def _toggle_startup(self):
        want = bool(self.var_startup.get())
        ok, msg = set_startup_enabled(want)
        if not ok:
            self.var_startup.set(not want)
            self.log_ui(msg, 'err')
            messagebox.showerror('开机自动启动', msg, parent=self)
        else:
            self.log_ui(msg, 'ok')
            self.var_footer.set(msg)

    # ---------- 运行签到 ----------
    def start_run(self, reason='手动', interactive=True, sync=True, vendor=None):
        vendor = vendor or self.vendor
        if vendor not in VENDORS:
            return False
        label = VENDOR_NAMES[vendor]
        if self.running:
            if interactive:
                messagebox.showinfo('正在签到', '上一轮签到还没结束，请稍候…', parent=self)
            return False
        if self.web_running or self.switching:
            if interactive:
                messagebox.showinfo('请稍候', '浏览器授权 / 切换账号还没结束，完成后再签到。',
                                    parent=self)
            return False
        script = WB_CHECKIN_SCRIPT if vendor == 'workbuddy' else CHECKIN_SCRIPT
        if not os.path.isfile(script):
            self.log_ui('找不到 %s，无法签到' % os.path.basename(script), 'err')
            if interactive:
                messagebox.showerror('缺少脚本', '同目录下找不到 %s。' % os.path.basename(script),
                                     parent=self)
            return False
        if vendor == self.vendor:
            try:
                cfg = self.collect_config(strict=True)
            except ValueError as e:
                self.log_ui('配置有误：%s' % e, 'err')
                if interactive:
                    messagebox.showwarning('配置有误', str(e), parent=self)
                return False
            self.cfg = cfg
            self.cfgs[self.vendor] = cfg
            self._write_config_files()
        else:
            cfg = self.cfgs[vendor]
        accounts = [a for a in cfg.get('accounts', []) if a.get('enabled', True)]
        if not accounts:
            self.log_ui('%s 还没有可用账号，先点「读取本机账号」' % label, 'warn')
            if interactive:
                messagebox.showwarning('没有账号', '请先在「账号列表」读取或添加%s账号。' % label,
                                       parent=self)
                if vendor == self.vendor:
                    self.main_tabs.select(self.page_accounts)
            return False
        if vendor == 'workbuddy':
            payload = self.build_workbuddy_config(cfg)
            if not payload.get('accounts'):
                self.log_ui('账号缺少 accessToken / refreshToken，已跳过本轮', 'err')
                if interactive:
                    messagebox.showwarning('账号不完整', '请检查账号凭据是否填写完整。', parent=self)
                return False
        else:
            payload = self.build_trae_config(cfg)
            if not payload.get('accounts'):
                self.log_ui('账号缺少 refreshToken / accessToken，已跳过本轮', 'err')
                if interactive:
                    messagebox.showwarning('账号不完整', '请检查账号凭据是否填写完整。', parent=self)
                return False
            if sync and vendor == self.vendor and self._needs_device_sync() and os.path.isfile(TOKEN_SCRIPT):
                # 设备号不全时先同步本机客户端身份，避免拿错设备密钥续期（20403）
                if self._pending_run is None:
                    self._pending_run = (reason, interactive)
                    self.log_ui('检测到账号缺少设备号，先同步本机设备信息，随后自动开始签到…', 'head')
                    if not self.extracting:
                        self.extract_accounts(auto=True)
                return True

        self.running = True
        self._run_vendor = vendor
        self._run_interactive = interactive
        if self.api_events is not None:
            self.api_events.add('run_start', {'reason': reason, 'accounts': len(accounts),
                                              'vendor': vendor, 'label': label})
        self.btn_run.configure(state='disabled', text='签到中…')
        if vendor == self.vendor:
            self.var_chip_status.set('正在签到…')
            self.var_footer.set('正在签到，请稍候（多账号会逐个间隔请求）…')
        self.log_ui('', 'dim')
        prefix = '' if vendor == self.vendor else '[%s] ' % label
        self.log_ui('%s▶ %s 开始签到（%s），启用账号 %d 个' % (
            prefix, bj_now().strftime('%H:%M:%S'), reason, len(accounts)), 'head')
        threading.Thread(target=self._run_worker, args=(payload, reason, vendor),
                         daemon=True).start()
        return True

    def _run_worker(self, payload, reason, vendor='trae'):
        env = os.environ.copy()
        if vendor == 'workbuddy':
            env.pop('WORKBUDDY_CONFIG', None)
            env['WORKBUDDY_CONFIG'] = json.dumps(payload, ensure_ascii=False)
            push = payload.get('push') or {}
            if push.get('qywxToken'):
                env['QYWX_TOKEN'] = str(push['qywxToken'])
            if push.get('plusplusToken'):
                env['PLUSPLUS_TOKEN'] = str(push['plusplusToken'])
            script = WB_CHECKIN_SCRIPT
        else:
            for key in ('TRAE_CONFIG', 'TRAE_ACCOUNTS', 'TRAE_ONLY'):
                env.pop(key, None)
            env['TRAE_CONFIG'] = json.dumps(payload, ensure_ascii=False)
            script = CHECKIN_SCRIPT
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUNBUFFERED'] = '1'
        try:
            proc = subprocess.Popen(
                [sys.executable, '-u', script],
                cwd=HERE, env=env, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW)
        except Exception as e:
            self.msgq.put(('run_done', {'code': -1, 'reason': reason, 'vendor': vendor,
                                        'error': str(e), 'lines': []}))
            return
        lines = []
        for raw in iter(proc.stdout.readline, b''):
            line = raw.decode('utf-8', 'replace').rstrip('\r\n')
            lines.append(line)
            if not line.lstrip().startswith(RESULT_JSON_PREFIX):
                self.msgq.put(('log', line))
        proc.wait()
        self.msgq.put(('run_done', {'code': proc.returncode, 'reason': reason,
                                    'vendor': vendor, 'error': '', 'lines': lines}))

    def refresh_list(self):
        """整表刷新：先重画本地状态，再去服务端拉一次实时积分。"""
        if self.running or self.web_running or self.switching:
            self.log_ui('有任务在进行，稍后再刷新', 'warn')
            return
        self.load_config(self.vendor)
        self.cfg = self.cfgs[self.vendor]
        self._credits_pending = True        # 先挂「刷新中」，避免旧积分闪一下
        self._sync_tokens_from_cache()
        if self.vendor == 'trae':
            self._auto_bind_accounts()
        self.refresh_status()
        self.refresh_live_account()
        self.log_ui('列表已刷新（%d 个账号），正在拉取实时积分…'
                    % len(self.cfg.get('accounts') or []), 'dim')
        self._refresh_credits()

    def _refresh_credits(self, vendor=None):
        """后台拉取每个账号的实时积分，并写回配置（下次启动先用它，再自动刷新）。"""
        vendor = vendor or self.vendor
        cfg = self.cfgs.get(vendor) or {}
        accounts = [copy.deepcopy(a) for a in cfg.get('accounts', []) if a.get('enabled', True)]
        accounts = [a for a in accounts if a.get('accessToken') or a.get('refreshToken')]
        if not accounts:
            if vendor == self.vendor and hasattr(self, '_credits_pending'):
                self._credits_pending = False
                try:
                    self.refresh_status()
                except Exception:
                    pass
            return
        if vendor == self.vendor:
            self._credits_pending = True
            self.refresh_status()
            self.var_chip_status.set('正在刷新积分 0/%d…' % len(accounts))
        threading.Thread(target=self._credits_worker, args=(accounts, vendor),
                         daemon=True).start()

    def _credits_worker(self, accounts, vendor='trae'):
        total = len(accounts)
        if vendor == 'workbuddy':
            cache = WB.load_cache() if WB is not None else {}
            for index, acc in enumerate(accounts, 1):
                value = None
                if WB is not None:
                    try:
                        WB.apply_cache([acc], cache)
                        value = WB.fetch_credits(acc, cache)
                    except Exception:                        # noqa: BLE001
                        value = None
                if WB is not None:
                    WB.save_cache(cache)
                self.msgq.put(('credits', {'vendor': 'workbuddy', 'index': index, 'total': total,
                                           'uid': str(acc.get('uid') or ''),
                                           'name': acc.get('name'), 'value': value}))
            return
        try:
            import trae_checkin as checkin
            cache = checkin.load_cache()
        except Exception:                                   # noqa: BLE001
            checkin, cache = None, {}
        for index, acc in enumerate(accounts, 1):
            value = None
            if checkin is not None:
                try:
                    value = checkin.fetch_credits(acc, cache)
                except Exception:                            # noqa: BLE001
                    value = None
            self.msgq.put(('credits', {'vendor': 'trae', 'index': index, 'total': total,
                                       'uid': str(acc.get('uid') or ''),
                                       'name': acc.get('name'), 'value': value}))

    def _on_credits(self, payload):
        vendor = payload.get('vendor') or self.vendor
        cfg = self.cfgs.get(vendor) or {}
        uid = str(payload.get('uid') or '')
        name = payload.get('name')
        value = payload.get('value')
        if value is not None:
            for acc in cfg.get('accounts', []):
                matched = ((uid and str(acc.get('uid') or '') == uid)
                           or (not uid and str(acc.get('name') or '') == name))
                if matched:
                    acc['credits'] = round(float(value), 2)
                    acc['creditsDate'] = today_str()
                    break
        index = int(payload.get('index') or 0)
        total = int(payload.get('total') or 0)
        if vendor != self.vendor:
            if index >= total:
                self._write_config_file(vendor, cfg)
            return
        if index >= total:
            self._credits_pending = False
            self.refresh_status()
            self.save_config(silent=True)      # 把最新积分存进配置，下次先用缓存
            self._sync_tokens_from_cache(vendor)
            self._refresh_api_snapshot()
            self.var_footer.set('积分已刷新 · %s' % bj_now().strftime('%H:%M:%S'))
            self.log_ui('积分已刷新并写入缓存', 'dim')
        else:
            self.var_chip_status.set('正在刷新积分 %d/%d…' % (index, total))

    def _sync_tokens_from_cache(self, vendor=None):
        """把签到进程续期后的新 token 合并回面板配置。

        续期会轮换 refreshToken：配置里留着旧的那条，「切换客户端账号」就会把
        已失效的 token 写进客户端，客户端随后会掉登录。
        """
        vendor = vendor or self.vendor
        cfg = self.cfgs.get(vendor) or {}
        accounts = cfg.get('accounts') or []
        if not accounts:
            return
        changed = False
        if vendor == 'workbuddy':
            if WB is None:
                return
            before = {acct_key(a): (a.get('accessToken'), a.get('refreshToken')) for a in accounts}
            try:
                count = WB.apply_cache(accounts, WB.load_cache())
            except Exception as exc:                        # noqa: BLE001
                self.log_ui('合并 WorkBuddy 续期 token 失败：%s' % exc, 'dim')
                return
            changed = count > 0
            label = '已用续期后的新 token 更新 %d 个 WorkBuddy 账号的配置' % count
        else:
            try:
                import contextlib
                import io
                import trae_checkin as checkin
                before = {str(a.get('uid') or a.get('name')): a.get('refreshToken')
                          for a in accounts}
                # 它内部会 print 一行缓存提示；面板里没有控制台，顺手吞掉（避免 pythonw 下没有 stdout）
                with contextlib.redirect_stdout(io.StringIO()):
                    checkin.apply_cache(accounts)
            except Exception as exc:                        # noqa: BLE001
                self.log_ui('合并续期 token 失败：%s' % exc, 'dim')
                return
            n = len([a for a in accounts
                     if before.get(str(a.get('uid') or a.get('name')), None)
                     not in (None, a.get('refreshToken'))])
            changed = n > 0
            label = '已用续期后的新 token 更新 %d 个账号的配置' % n
        if changed:
            if vendor == self.vendor:
                self._after_accounts_changed(label)
            else:
                self._write_config_file(vendor, cfg)

    def _on_run_done(self, result):
        vendor = result.get('vendor') or self._run_vendor or self.vendor
        self.running = False
        self._run_vendor = None
        self.btn_run.configure(state='normal', text='立即签到')
        self._sync_tokens_from_cache(vendor)
        self._refresh_credits(vendor)
        if result.get('error'):
            self.log_ui('%s 启动签到进程失败：%s' % (
                VENDOR_NAMES.get(vendor, vendor), result['error']), 'err')
            self.var_footer.set('签到进程启动失败')
            if self.api_events is not None:
                self.api_events.add('run_error', {
                    'vendor': vendor,
                    'label': VENDOR_NAMES.get(vendor, vendor),
                    'reason': result.get('reason') or '',
                    'error': str(result['error'])[:300]})
            if self._run_interactive:
                messagebox.showerror('签到失败', result['error'], parent=self)
            return
        lines = result.get('lines') or []
        parsed = {}
        details = {}
        structs = []
        for line in lines:
            text = line.strip()
            if text.startswith(RESULT_JSON_PREFIX):
                try:
                    item = json.loads(text[len(RESULT_JSON_PREFIX):].strip())
                    if isinstance(item, dict):
                        structs.append(item)
                except Exception:
                    pass
                continue
            m = RESULT_RE.match(line)
            if m:
                name = m.group(2).strip()
                parsed[name] = m.group(1)
                details[name] = (m.group(3) or '').strip()
        for item in structs:
            name = str(item.get('name') or '').strip()
            status = str(item.get('status') or '').strip()
            if name and status and name not in parsed:
                parsed[name] = status
                details[name] = str(item.get('detail') or '').strip()
        bad = [name for name, status in parsed.items() if status in BAD_STATUS]
        done, total = self.count_done(vendor)
        if vendor == self.vendor:
            self.refresh_status()
        label = VENDOR_NAMES.get(vendor, vendor)
        if total == 0:
            summary = '没有可签到账号'
            level = 'warn'
        elif done >= total:
            summary = '全部完成：%d/%d 个账号已签到' % (done, total)
            level = 'ok'
        else:
            summary = '已完成 %d/%d，还有 %d 个未签' % (done, total, total - done)
            level = 'warn'
        if bad:
            summary += '（%s）' % '、'.join(bad[:3])
        self.log_ui('⏹ %s本轮结束：%s（退出码 %s）' % (label + ' ' if vendor != self.vendor else '',
                                                    summary, result.get('code')), level)
        if vendor == self.vendor:
            self.var_footer.set(summary)
        if result.get('code') not in (0, None) and done < total and vendor == 'trae':
            self.log_ui('提示：最常见原因是 refreshToken 过期或设备号不对，'
                        '可点「读取本机账号」重新提取。', 'dim')
        if vendor == 'trae' and any(('20403' in line) or ('Token device not match' in line)
                                    for line in lines):
            self.log_ui('提示：该账号的 token 与设备号不匹配。面板已按客户端设备号自动匹配密钥；'
                        '若仍失败，请确认对应客户端（如 TRAE SOLO CN）仍保持登录后，'
                        '点「读取本机账号」同步设备号再签到。', 'warn')
        if vendor == 'workbuddy' and bad:
            self.log_ui('提示：WorkBuddy 签到失败多为登录态过期；在客户端重新登录后点'
                        '「读取本机账号」更新 token 即可。', 'dim')
        self._plan_retry(vendor)
        self._update_chips()
        self._publish_run_result(result, parsed, details, summary, done, total, bad,
                                 vendor, structs)
        if self._run_interactive:
            messagebox.showinfo('%s 签到完成' % label,
                                summary + '\n\n详细过程见「运行日志」。', parent=self)

    def _publish_run_result(self, result, parsed, details, summary, done, total, bad,
                            vendor='trae', structs=None):
        """把本轮结果写进接口事件流，AstrBot 那边按 cursor 增量取。"""
        all_done = total > 0 and done >= total
        label = VENDOR_NAMES.get(vendor, vendor)
        self._last_run_summary[vendor] = {
            'vendor': vendor,
            'label': label,
            'at': bj_now().isoformat(timespec='seconds'),
            'reason': result.get('reason') or '',
            'code': result.get('code'),
            'summary': summary,
            'done': done,
            'total': total,
            'allDone': all_done,
        }
        self._refresh_api_snapshot()
        if self.api_events is None:
            return
        accounts_payload = []
        if structs:
            for item in structs:
                accounts_payload.append({
                    'name': item.get('name') or '账号',
                    'uid': item.get('uid') or '',
                    'region': item.get('region'),
                    'regionLabel': item.get('regionLabel'),
                    'status': item.get('status') or '',
                    'ok': bool(item.get('ok', (item.get('status') or '') not in BAD_STATUS)),
                    'detail': str(item.get('detail') or '')[:240],
                    'credits': item.get('credits'),
                    'creditsBefore': item.get('creditsBefore'),
                    'creditsAfter': item.get('creditsAfter'),
                    'creditsDelta': item.get('creditsDelta'),
                    'gained': item.get('gained'),
                    'streakDays': item.get('streakDays'),
                })
        else:
            for name, status in parsed.items():
                accounts_payload.append({
                    'name': name,
                    'uid': '',
                    'status': status,
                    'ok': status not in BAD_STATUS,
                    'detail': (details.get(name) or '')[:240],
                    'credits': None, 'creditsBefore': None, 'creditsAfter': None,
                    'creditsDelta': None, 'gained': None, 'streakDays': None,
                })
        self.api_events.add('run_done', {
            'vendor': vendor,
            'label': label,
            'reason': result.get('reason') or '',
            'code': result.get('code'),
            'summary': summary,
            'done': done,
            'total': total,
            'allDone': all_done,
            'bad': bad,
            'accounts': accounts_payload,
        })

    # ---------- 自动调度 ----------
    def _plan_retry(self, vendor=None):
        vendor = vendor or self.vendor
        st = self.retry_state[vendor]
        st['at'] = None
        label = VENDOR_NAMES.get(vendor, vendor)
        prefix = ('[%s] ' % label) if vendor != self.vendor else ''
        if self.all_done(vendor):
            if vendor == self.vendor:
                self.log_ui('🎉 今日所有启用账号都已签到', 'ok')
                self.var_footer.set('今日所有账号已签到完成')
            return
        try:
            sch = self.collect_config(strict=False)['schedule']
        except Exception:
            return
        if not sch['retryEnabled']:
            return
        now = bj_now()
        hhmm = parse_hhmm(sch['retryDeadline'], (23, 30))
        deadline = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)
        if now >= deadline:
            self.log_ui('%s已过补签截止时间，今日不再自动重试' % prefix, 'warn')
            return
        if st['count'] >= int(sch['retryMax']):
            self.log_ui('%s已达到最大补签次数（%s 次），今日停止自动重试'
                        % (prefix, sch['retryMax']), 'warn')
            return
        st['at'] = now + timedelta(minutes=int(sch['retryIntervalMin']))
        # 冷却中的账号到点就能补签，不必干等一整段补签间隔
        state = read_state(vendor)
        done = state.get('done') or {}
        waits = []
        for acc in self.enabled_accounts(vendor):
            key = acct_key(acc)
            if key in done:
                continue
            left = cooldown_left((state.get('cooldown') or {}).get(key))
            if left > 0:
                waits.append(left)
        if waits:
            sooner = now + timedelta(seconds=min(waits) + 60)
            if sooner < st['at']:
                st['at'] = sooner
        st['count'] += 1
        self.log_ui('%s已安排自动补签：%s（今日第 %d/%d 次）' % (
            prefix, st['at'].strftime('%H:%M'), st['count'], sch['retryMax']), 'warn')
        if vendor == self.vendor:
            self.var_footer.set('将在 %s 自动补签未完成账号' % st['at'].strftime('%H:%M'))

    def all_done(self, vendor=None):
        done, total = self.count_done(vendor)
        return total > 0 and done >= total

    def _tick(self):
        try:
            self._auto_checks()
            self._refresh_api_snapshot()
            if self.webui_server is not None:
                self._update_webui_status_label()
        except Exception:
            self.log_ui('调度异常：%s' % traceback.format_exc(limit=1), 'err')
        # WebUI 开着时加快刷新，让浏览器看到的状态更及时；
        # 缩到托盘后没必要每 15 秒醒一次，后台把心跳拉到 30 秒，省 CPU
        if self.webui_server is not None:
            interval = 3000
        else:
            interval = 30000 if self._is_hidden() else 15000
        self.after(interval, self._tick)

    def _is_hidden(self):
        try:
            return self.state() == 'withdrawn'
        except Exception:
            return False

    def _startup_catchup(self):
        """打开面板时先看今天签没签：没签就立刻补，不必干等到定时点。"""
        if self._startup_catchup_done or self.selftest:
            return
        if self.running or self.extracting or self.web_running or self.switching:
            self._startup_catchup_tries += 1
            if self._startup_catchup_tries <= 15:
                self.after(2000, self._startup_catchup)      # 等启动时的账号提取先收尾
            return
        self._startup_catchup_done = True
        for vendor in VENDORS:
            cfg = self.cfgs[vendor]
            if not cfg.get('accounts'):
                continue
            if not bool((cfg.get('schedule') or {}).get('catchUp', True)):
                continue
            if self.all_done(vendor):
                continue
            self._catchup_pending[vendor] = True
        self._maybe_start_catchup()

    def _maybe_start_catchup(self):
        if self.running or self.extracting or self.web_running or self.switching:
            return
        for vendor in VENDORS:
            if not self._catchup_pending.get(vendor):
                continue
            self._catchup_pending[vendor] = False
            cfg = self.cfgs[vendor]
            if not cfg.get('accounts') or self.all_done(vendor):
                continue
            if not bool((cfg.get('schedule') or {}).get('catchUp', True)):
                continue
            self.log_ui('检测到今日还有 %s 账号未签到，立即补签'
                        % VENDOR_NAMES[vendor], 'head')
            self.start_run('启动补签', interactive=False, vendor=vendor)
            break

    def _vlog(self, vendor, message, tag=None):
        prefix = '' if vendor == self.vendor else '[%s] ' % VENDOR_NAMES[vendor]
        self.log_ui(prefix + message, tag)

    def _auto_checks(self):
        now = bj_now()
        today = now.strftime('%Y-%m-%d')
        for vendor in VENDORS:
            st = self.retry_state[vendor]
            if st['date'] != today:
                st['date'] = today
                st['count'] = 0
                st['at'] = None
        try:
            cfg = self.collect_config(strict=False)
        except Exception:
            return
        sch = cfg['schedule']
        hhmm = parse_hhmm(sch['time'], DEFAULT_SIGN_HHMM)
        sched_today = now.replace(hour=hhmm[0], minute=hhmm[1], second=0, microsecond=0)

        self._maybe_start_catchup()

        for vendor in VENDORS:
            st = self.retry_state[vendor]
            vcfg = self.cfgs[vendor]
            if not [a for a in vcfg.get('accounts', []) if a.get('enabled', True)]:
                continue
            if (not self.running and str(vcfg.get('lastAutoDate') or '') != today
                    and now >= sched_today):
                if self.all_done(vendor):
                    vcfg['lastAutoDate'] = today
                    self._write_config_file(vendor, vcfg)
                    self._vlog(vendor, '今日账号均已签到，跳过定时任务', 'dim')
                elif sch['catchUp'] or now < sched_today + timedelta(minutes=15):
                    # 只有真的启动成功才记 lastAutoDate；失败留到 5 分钟后再试，
                    # 否则一次配置问题就会把当天的自动签到吞掉。
                    fail_at = self._auto_fail_at.get(vendor)
                    if fail_at and (now - fail_at) < timedelta(minutes=5):
                        pass
                    else:
                        started = self.start_run('每日定时 %02d:%02d' % (hhmm[0], hhmm[1]),
                                                 interactive=False, vendor=vendor)
                        if started:
                            vcfg['lastAutoDate'] = today
                            self._write_config_file(vendor, vcfg)
                            self._auto_fail_at[vendor] = None
                            self._vlog(vendor, '到达定时时间 %02d:%02d，已开始自动签到'
                                       % (hhmm[0], hhmm[1]), 'head')
                        else:
                            self._auto_fail_at[vendor] = now
                            self._vlog(vendor, '自动签到没能启动（账号或配置不完整），5 分钟后重试', 'err')

            if st['at'] and not self.running and bj_now() >= st['at']:
                st['at'] = None
                if self.all_done(vendor):
                    self._vlog(vendor, '今日账号均已签到，取消补签', 'dim')
                else:
                    hhmm_dl = parse_hhmm(sch['retryDeadline'], (23, 30))
                    deadline = bj_now().replace(hour=hhmm_dl[0], minute=hhmm_dl[1],
                                                second=0, microsecond=0)
                    if bj_now() >= deadline:
                        self._vlog(vendor, '已过补签截止时间，取消补签', 'warn')
                    else:
                        self._vlog(vendor, '开始自动补签（第 %d 次）' % st['count'], 'head')
                        if not self.start_run('自动补签 第%d次' % st['count'],
                                              interactive=False, vendor=vendor):
                            st['at'] = None
        self._update_chips()

    # ---------- 日志 ----------
    def log_ui(self, message, tag=None):
        stamp = bj_now().strftime('%H:%M:%S')
        line = message if message == '' else '[%s] %s' % (stamp, message)
        self._append_log(line, tag)
        self._file_log(line)

    def log_raw(self, line):
        self._append_log(line, self._tag_for(line))
        self._file_log('[%s] %s' % (bj_now().strftime('%H:%M:%S'), line))

    @staticmethod
    def _tag_for(line):
        if any(k in line for k in ('❌', '失败', '鉴权失败', '异常', '[X]')):
            return 'err'
        if any(k in line for k in ('⚠️', '待重试', '冷却', '读取失败')):
            return 'warn'
        if any(k in line for k in ('✅', '🎉', '成功', '[OK]')):
            return 'ok'
        return None

    def _append_log(self, line, tag=None):
        self.log_text.configure(state='normal')
        self.log_text.insert('end', line + '\n', tag or ())
        self.log_text.configure(state='disabled')
        if self.var_autoscroll.get():
            self.log_text.see('end')

    @staticmethod
    def _file_log(line):
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            path = os.path.join(LOG_DIR, bj_now().strftime('%Y-%m-%d') + '.log')
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
        except Exception:
            pass

    def clear_log(self):
        self.log_text.configure(state='normal')
        self.log_text.delete('1.0', 'end')
        self.log_text.configure(state='disabled')

    def _pump(self):
        try:
            while True:
                kind, payload = self.msgq.get_nowait()
                if kind == 'log':
                    self.log_raw(payload)
                elif kind == 'run_done':
                    self._on_run_done(payload)
                elif kind == 'extract_accounts':
                    self._on_extract_accounts(payload)
                elif kind == 'extract_keys':
                    self._on_extract_keys(payload)
                elif kind == 'web_login_done':
                    self._on_web_login_done(payload)
                elif kind == 'wb_web_login_done':
                    self._on_wb_web_login_done(payload)
                elif kind == 'web_url':
                    self._web_url = str(payload or '')
                elif kind == 'switch_done':
                    self._on_switch_done(payload)
                elif kind == 'credits':
                    self._on_credits(payload)
                elif kind == 'credits_live':
                    self._on_live_credits(payload)
                elif kind == 'tray_show':
                    self._show_window()
                elif kind == 'tray_run':
                    self._show_window()
                    self.start_run('托盘')
                elif kind == 'tray_exit':
                    self.quit_app()
                elif kind == 'api_cmd':
                    self._on_api_cmd(payload)
        except queue.Empty:
            pass
        self.after(120, self._pump)

    # ---------- 配置回填 ----------
    def _apply_config_to_widgets(self):
        sch = self.cfg.get('schedule') or {}
        self.var_time.set(str(sch.get('time') or DEFAULT_SIGN_TIME))
        self.var_retry.set(bool(sch.get('retryEnabled', True)))
        self.var_retry_min.set(str(sch.get('retryIntervalMin') or 60))
        self.var_retry_max.set(str(sch.get('retryMax') or 6))
        self.var_deadline.set(str(sch.get('retryDeadline') or '23:30'))
        self.var_catchup.set(bool(sch.get('catchUp', True)))
        self.var_startup.set(startup_enabled())

        push = self.cfg.get('push') or {}
        self.var_qywx.set(str(push.get('qywxToken') or ''))
        self.var_plusplus.set(str(push.get('plusplusToken') or ''))

        # Trae 设备密钥始终回填 Trae 自己的配置（切到 WorkBuddy 时该卡片隐藏）
        dev = (self.cfgs.get('trae') or {}).get('device') or {}
        self.var_dev_mid.set(str(dev.get('machineId') or ''))
        self.var_dev_did.set(str(dev.get('deviceId') or ''))
        self.var_dev_name.set(str(dev.get('name') or ''))
        self.var_dev_model.set(str(dev.get('model') or ''))
        self.var_dev_brand.set(str(dev.get('brand') or ''))
        text_set(self.txt_dev_key, str(dev.get('keyPem') or ''))
        text_set(self.txt_dev_pub, str(dev.get('pubPem') or ''))

        # 机器人接口与 WebUI 设置
        api_conf = self.cfg.get('api') or {}
        self.var_api_enabled.set(bool(api_conf.get('enabled', True)))
        self.var_api_host.set(str(api_conf.get('host') or '127.0.0.1'))
        self.var_api_port.set(str(api_conf.get('port') or 8791))
        self.var_api_token.set(str(api_conf.get('token') or ''))
        self.var_api_password.set(str(api_conf.get('password') or ''))
        webui_conf = self.cfg.get('webui') or {}
        self.var_webui_enabled.set(bool(webui_conf.get('enabled', False)))
        self.var_webui_host.set(str(webui_conf.get('host') or '127.0.0.1'))
        self.var_webui_port.set(str(webui_conf.get('port') or 8792))
        self._update_webui_status_label()
        self._refresh_webui_users()

    # ---------- 生命周期 ----------
    def _on_tk_error(self, exc, value, tb):
        detail = ''.join(traceback.format_exception(exc, value, tb))
        self.log_ui('界面异常：%s' % detail.strip().splitlines()[-1], 'err')
        messagebox.showerror('程序异常', detail[-1200:], parent=self)

    def _on_close(self):
        """关闭窗口 = 收进托盘，签到照常进行；真要退出走托盘菜单。"""
        if self.tray is not None and self.tray.ok:
            self.save_config(silent=True)
            self._hide_to_tray()
            return
        self.quit_app(ask=True)

    def quit_app(self, ask=False):
        if ask:
            if self.running and not messagebox.askyesno(
                    '正在签到', '签到还在进行中，确定退出吗？', parent=self):
                return
            if self.switching and not messagebox.askyesno(
                    '正在切换账号', '客户端正在切换账号，此时退出可能留下半新半旧的登录态。\n'
                                    '确定退出吗？', parent=self):
                return
            if self.web_running and not messagebox.askyesno(
                    '正在授权', '浏览器授权还没结束，确定退出吗？', parent=self):
                return
        if self.running and not ask:
            # 从托盘退出时也要留个确认，避免手滑把正在跑的签到杀掉
            self._show_window()
            if not messagebox.askyesno('正在签到', '签到还在进行中，确定退出吗？', parent=self):
                return
        if self.web_running:
            self.web_stop.set()
        if self.web_dialog:
            self.web_dialog.close()
            self.web_dialog = None
        self.save_config(silent=True)
        self._stop_webui()
        self._stop_api()
        if self.tray is not None:
            self.tray.destroy()
            self.tray = None
        # 销毁根窗口后 mainloop 自然结束，不用 sys.exit（Tk 回调里抛 SystemExit 会被吞掉）
        self.destroy()


def main():
    selftest = '--selftest' in sys.argv[1:]
    # 无显示环境（服务器 / SSH / 无 X11）下 Tk 根本起不来，不要让它卡在那里：
    # 直接告诉用户改用无界面调度器，别在界面上死等。
    if os.name != 'nt' and not (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):
        print('当前环境没有图形显示（无 DISPLAY），桌面面板无法启动。')
        print('服务器上请改用：python3 %s' % os.path.join(HERE, 'trae_daemon.py'))
        print('只签一次：    python3 trae_daemon.py --once')
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    # 后台常驻后重复双击会开出一堆进程，这里只放行一个
    if not selftest and not acquire_single_instance():
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo('已在运行',
                                '面板已经在后台运行，点任务栏通知区的托盘图标即可打开。',
                                parent=root)
            root.destroy()
        except Exception:
            pass
        return
    app = App(selftest=selftest)
    if selftest:
        app.update()
        app.apply_theme('dark', save=False)
        app.update()
        app.apply_theme('light', save=False)
        app.update()
        print('selftest ok: %dx%d theme=%s' % (
            app.winfo_width(), app.winfo_height(), app.theme_name))
        app.destroy()
        return
    app.mainloop()


if __name__ == '__main__':
    main()
