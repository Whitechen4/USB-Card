# -*- coding: utf-8 -*-
r"""
USB 卡片 —— 桌面悬浮小窗，按体积画 U 盘一级目录

四种预设：
  · 树图    —— SpaceSniffer 那种方块图，体积越大面积越大，显示全部目录
  · 条形    —— 一行一个目录，长度按体积
  · 列表    —— 名称 + 体积 + 占比
  · 四格    —— 2x2 卡片，只放最大的 4 项

· 首次扫描写进 <U盘>\.usbcard\manifest.json（隐藏），之后直接读缓存，不重复扫盘
· Ctrl+Alt+U 打开 U 盘；托盘图标点一下出设置
· 开机自启（HKCU\...\Run，免管理员）
"""

from __future__ import annotations

import colorsys
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

APP_NAME = "USBCard"
APP_TITLE = "USB 卡片"

user32 = ctypes.windll.user32
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

HWND_BOTTOM = 1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001
HOTKEY_ID = 0xA17

DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
DRIVE_REMOTE = 4

IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
BUS_USB = 7

CACHE_DIR_NAME = ".usbcard"
CACHE_FILE = "manifest.json"
SKIP_NAMES = {"$recycle.bin", "system volume information", CACHE_DIR_NAME, "recycler"}

FONT = "Microsoft YaHei UI"

THEMES = {
    "dark": {
        "bg": "#16181c", "head": "#1b1d21", "card": "#26292e", "card_hover": "#31353b",
        "edge": "#2f333a", "text": "#e8eaed", "muted": "#9aa0a6", "track": "#3a3e45",
        "accent": "#5b9dff",
        "palette": ["#4a7fd4", "#3f9e74", "#a8892f", "#b06a3c", "#8a5fb0",
                    "#3f8fa8", "#a85050", "#5a7fa8", "#6b8f3a", "#9a5f8a"],
    },
    "light": {
        "bg": "#eceef1", "head": "#f5f6f8", "card": "#ffffff", "card_hover": "#f7f8fa",
        "edge": "#e1e3e7", "text": "#1f2328", "muted": "#6b7280", "track": "#e6e8ec",
        "accent": "#2f6fed",
        "palette": ["#7aa5e8", "#7cc2a0", "#d9bd72", "#d8a077", "#b79acf",
                    "#7fb8c8", "#cf8e8e", "#93aecb", "#a9c07c", "#c493ae"],
    },
    # 黑灰白：背景近黑，方块按体积从白到黑渐变
    "mono": {
        "bg": "#0b0b0b", "head": "#111111", "card": "#191919", "card_hover": "#232323",
        "edge": "#282828", "text": "#f2f2f2", "muted": "#9a9a9a", "track": "#2e2e2e",
        "accent": "#ffffff",
        "ramp": ["#fafafa", "#1c1c1c"],
        "palette": ["#fafafa"],
    },
    # 纯色墙：整面墙同一色相，按体积由本色渐变到深色
    "custom": {
        "bg": "#0c0d10", "head": "#121317", "card": "#1a1c20", "card_hover": "#24262b",
        "edge": "#2a2c32", "text": "#f2f3f5", "muted": "#9aa0a6", "track": "#2f3238",
        "accent": "#ffffff",
        "base": "#2f6fed",
        "palette": ["#2f6fed"],
    },
}

COLOR_PRESETS = [
    ("纯蓝", "#2f6fed"), ("纯红", "#d93a3a"), ("纯绿", "#2fa06a"),
    ("纯橙", "#e08a2e"), ("纯紫", "#8a5fb0"), ("纯青", "#2fa8b8"),
]

PRESETS = {
    "treemap": {"label": "树图", "w": 430, "h": 320,
                "desc": "面积＝体积"},
    "bars": {"label": "条形", "w": 380, "h": 400,
             "desc": "长度按体积"},
    "list": {"label": "列表", "w": 330, "h": 430,
             "desc": "名称+体积"},
    "cards": {"label": "四格", "w": 333, "h": 363,
              "desc": "最大 4 项"},
}


# ------------------------------------------------------------------ 配置
def config_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "config.json")


DEFAULT_CONFIG = {
    "drive": "",
    "preset": "treemap",
    "scale": 1.0,
    "corner": "top-right",
    "margin": 24,
    "theme": "dark",
    "accent_color": "#2f6fed",
    "hotkey_spec": "Ctrl+Alt+U",
    "autostart": True,
    "always_bottom": True,
    "hide_scan_prompt": True,
    "hide_autoplay": True,
}


class Config:
    def __init__(self):
        self.data = dict(DEFAULT_CONFIG)
        self.existed = os.path.isfile(config_path())
        try:
            with open(config_path(), "r", encoding="utf-8-sig") as f:
                self.data.update(json.load(f) or {})
        except Exception:
            pass

    def __getitem__(self, k):
        return self.data.get(k, DEFAULT_CONFIG.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v
        self.save()

    def update(self, **kw):
        self.data.update(kw)
        self.save()

    def save(self):
        try:
            with open(config_path(), "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
        except Exception:
            pass


# ------------------------------------------------------------ 自动播放
AUTOPLAY_ITEMS = (
    (r"Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers",
     "DisableAutoplay", 1),
    (r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer",
     "NoDriveTypeAutoRun", 0xFF),
)


def _reg_read(key, name):
    """读 HKCU 值，返回 (value, type)，不存在返回 None。"""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            v, t = winreg.QueryValueEx(k, name)
            return [v, t]
    except FileNotFoundError:
        return None
    except Exception:
        return None


def _reg_write(key, name, value, vtype=None):
    import winreg
    vtype = vtype or winreg.REG_DWORD
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        winreg.SetValueEx(k, name, 0, vtype, value)


def _reg_delete(key, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except FileNotFoundError:
        pass
    except Exception:
        pass


def apply_autoplay_off(cfg: "Config"):
    """关掉「插入 U 盘自动弹资源管理器」。先备份原值，取消时能还原。"""
    if cfg.data.get("autoplay_backup") is not None:
        return
    backup = {}
    for key, name, _v in AUTOPLAY_ITEMS:
        backup[name] = _reg_read(key, name)
    cfg.data["autoplay_backup"] = backup
    cfg.save()
    for key, name, value in AUTOPLAY_ITEMS:
        try:
            _reg_write(key, name, value)
        except Exception:
            pass


def restore_autoplay(cfg: "Config"):
    backup = cfg.data.get("autoplay_backup")
    if backup is None:
        return
    for key, name, _v in AUTOPLAY_ITEMS:
        old = backup.get(name)
        try:
            if old is None:
                _reg_delete(key, name)
            else:
                _reg_write(key, name, old[0], old[1])
        except Exception:
            pass
    cfg.data.pop("autoplay_backup", None)
    cfg.save()


# ------------------------------------------------------------------ 磁盘
def human(n) -> str:
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return ("%d %s" % (n, u)) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024.0
    return "0 B"


def volume_info(root: str):
    label = ctypes.create_unicode_buffer(261)
    try:
        kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), label, 261,
                                       None, None, None, None, 0)
    except Exception:
        label = ctypes.create_unicode_buffer("")
    total = ctypes.c_ulonglong(0)
    free = ctypes.c_ulonglong(0)
    try:
        kernel32.GetDiskFreeSpaceExW(ctypes.c_wchar_p(root), ctypes.byref(free),
                                     ctypes.byref(total), None)
    except Exception:
        pass
    return (label.value or "", total.value, free.value)


class _STORAGE_PROPERTY_QUERY(ctypes.Structure):
    _fields_ = [("PropertyId", ctypes.c_uint32),
                ("QueryType", ctypes.c_uint32),
                ("AdditionalParameters", ctypes.c_ubyte * 1)]


def usb_bus(root: str):
    try:
        handle = kernel32.CreateFileW(ctypes.c_wchar_p("\\\\.\\" + root[:2]), 0,
                                      0x00000001 | 0x00000002, None, 3, 0, None)
    except Exception:
        return (None, None)
    if not handle or handle == ctypes.c_void_p(-1).value:
        return (None, None)
    try:
        q = _STORAGE_PROPERTY_QUERY()
        buf = ctypes.create_string_buffer(1024)
        returned = wt.DWORD(0)
        ok = kernel32.DeviceIoControl(handle, IOCTL_STORAGE_QUERY_PROPERTY,
                                      ctypes.byref(q), ctypes.sizeof(q),
                                      buf, len(buf), ctypes.byref(returned), None)
        if not ok:
            return (None, None)
        return (buf.raw[28], buf.raw[10])
    finally:
        kernel32.CloseHandle(handle)


def list_drives():
    out = []
    mask = kernel32.GetLogicalDrives()
    for i in range(26):
        if not (mask & (1 << i)):
            continue
        root = chr(65 + i) + ":\\"
        try:
            t = kernel32.GetDriveTypeW(ctypes.c_wchar_p(root))
        except Exception:
            continue
        if t not in (DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_REMOTE):
            continue
        label, total, free = volume_info(root)
        if total == 0 and t != DRIVE_REMOTE:
            continue
        out.append((root, t, label, total, free))
    return out


def pick_drive(cfg: Config):
    env = os.environ.get("USBCARD_ROOT")
    if env and os.path.isdir(env):
        import shutil
        try:
            u = shutil.disk_usage(env)
            total, free = u.total, u.free
        except Exception:
            total, free = 0, 0
        return (env.rstrip("\\/") + "\\", DRIVE_FIXED, "测试", total, free)

    drives = list_drives()
    pinned = (cfg["drive"] or "").upper().rstrip("\\")
    if pinned:
        for d in drives:
            if d[0].upper().startswith(pinned):
                return d
    for d in drives:
        if d[1] == DRIVE_REMOVABLE:
            return d
    for d in drives:
        if d[1] == DRIVE_FIXED:
            bus, _ = usb_bus(d[0])
            if bus == BUS_USB:
                return d
    for d in drives:
        if d[1] == DRIVE_REMOTE:
            return d
    return None


# ------------------------------------------------------------- 体积扫描
def dir_size(path: str, stop_flag=None) -> int:
    total = 0
    stack = [path]
    while stack:
        if stop_flag is not None and stop_flag():
            break
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                        else:
                            total += e.stat(follow_symlinks=False).st_size
                    except (OSError, PermissionError):
                        continue
        except (OSError, PermissionError):
            continue
    return total


def scan_drive(root: str, stop_flag=None, progress=None):
    items = []
    total = 0
    try:
        entries = [e for e in os.scandir(root) if e.name.lower() not in SKIP_NAMES]
    except Exception:
        return [], 0
    n = len(entries)
    for i, e in enumerate(entries, 1):
        if stop_flag is not None and stop_flag():
            break
        try:
            if e.is_dir(follow_symlinks=False):
                size, is_dir = dir_size(e.path, stop_flag), True
            else:
                size, is_dir = e.stat().st_size, False
        except Exception:
            size, is_dir = 0, False
        items.append({"name": e.name, "size": size, "dir": is_dir})
        total += size
        if progress is not None:
            try:
                progress(i, n)
            except Exception:
                pass
    items.sort(key=lambda x: -x["size"])
    return items, total


# ------------------------------------------------------------------ 缓存
def cache_dir_for(root: str) -> str:
    return os.path.join(root, CACHE_DIR_NAME)


def local_cache_file(root: str) -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME, "cache")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, root[:2].replace(":", "") + ".json")


def read_cache(root: str):
    for p in (os.path.join(cache_dir_for(root), CACHE_FILE), local_cache_file(root)):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("drive") == root[:2].upper() and isinstance(data.get("items"), list):
                return data
        except Exception:
            continue
    return None


def write_cache(root: str, label: str, items, total):
    payload = {
        "version": 1, "drive": root[:2].upper(), "label": label,
        "scanned": int(time.time()), "total": total, "items": items[:200],
    }
    blob = json.dumps(payload, ensure_ascii=False, indent=1)
    try:
        d = cache_dir_for(root)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, CACHE_FILE), "w", encoding="utf-8") as f:
            f.write(blob)
        try:
            kernel32.SetFileAttributesW(ctypes.c_wchar_p(d), 0x02 | 0x04)
        except Exception:
            pass
        return True
    except Exception:
        pass
    try:
        with open(local_cache_file(root), "w", encoding="utf-8") as f:
            f.write(blob)
        return True
    except Exception:
        return False


# ------------------------------------------------------------- 绘制工具
def round_rect(cv, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    if r <= 0:
        return cv.create_rectangle(x1, y1, x2, y2, **kw)
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def _worst(row, length):
    s = float(sum(row))
    if s <= 0 or length <= 0:
        return 1e18
    rmax, rmin = max(row), min(row)
    return max(length * length * rmax / (s * s), (s * s) / (length * length * rmin))


def squarify(values, x, y, w, h):
    """squarified treemap：返回与 values 等长的 (x, y, w, h)。"""
    out = []
    if not values or w <= 0 or h <= 0:
        return out
    total = float(sum(values)) or 1.0
    areas = [max(v, 0) / total * (w * h) for v in values]
    i = 0
    n = len(areas)
    while i < n:
        if w <= 0.5 or h <= 0.5:
            for _ in range(i, n):
                out.append((x, y, max(w, 1), max(h, 1)))
            break
        horizontal = w >= h
        side = w if horizontal else h
        row = [areas[i]]
        j = i + 1
        while j < n:
            if _worst(row + [areas[j]], side) <= _worst(row, side):
                row.append(areas[j])
                j += 1
            else:
                break
        s = sum(row)
        if horizontal:
            rh = s / w if w else 0
            cx = x
            for a in row:
                rw = (a / rh) if rh else 0
                out.append((cx, y, rw, rh))
                cx += rw
            y += rh
            h -= rh
        else:
            rw = s / h if h else 0
            cy = y
            for a in row:
                rh2 = (a / rw) if rw else 0
                out.append((x, cy, rw, rh2))
                cy += rh2
            x += rw
            w -= rw
        i = j
    return out


def _k_of(cum, idx, n):
    """颜色随体积走的比例，开个 gamma 让前几名也拉得开。"""
    if cum is not None:
        k = cum
    elif n <= 1:
        k = 0.0
    else:
        k = idx / float(n - 1)
    k = min(1.0, max(0.0, k))
    return k ** 0.6


def shade(base, k):
    """把本色按 k 渐变到深色：k=0 就是本色，k=1 接近黑。"""
    try:
        r, g, b = (int(base[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:
        r = g = b = 128
    h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    l2 = max(0.06, l * (1.0 - 0.74 * k))
    s2 = min(1.0, s * (1.0 + 0.10 * k))
    r2, g2, b2 = colorsys.hls_to_rgb(h, l2, s2)
    return "#%02x%02x%02x" % (int(r2 * 255), int(g2 * 255), int(b2 * 255))


def pick_color(t, idx, n, cum=None):
    """纯色墙 → 同色相明暗渐变；黑灰白 → 白到黑；其余按调色板循环。"""
    base = t.get("base")
    if base:
        return shade(base, _k_of(cum, idx, n))
    ramp = t.get("ramp")
    if ramp:
        k = _k_of(cum, idx, n)
        a, b = ramp[0], ramp[1]
        ca = tuple(int(a[i:i + 2], 16) for i in (1, 3, 5))
        cb = tuple(int(b[i:i + 2], 16) for i in (1, 3, 5))
        mix = tuple(int(round(ca[i] + (cb[i] - ca[i]) * k)) for i in range(3))
        return "#%02x%02x%02x" % mix
    pal = t["palette"]
    return pal[idx % len(pal)]


def text_on(color):
    """按底色亮度挑黑字或白字。"""
    try:
        r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    except Exception:
        return "#ffffff"
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return "#101010" if lum > 0.55 else "#ffffff"


VK_EXTRA = {"Space": 0x20, "Tab": 0x09, "BackSpace": 0x08, "Insert": 0x2D,
            "Delete": 0x2E, "Home": 0x24, "End": 0x23, "Prior": 0x21, "Next": 0x22}
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NAMES = [(MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift"), (MOD_WIN, "Win")]


def vk_of(key):
    k = (key or "").strip()
    if len(k) == 1 and k.isalnum():
        return ord(k.upper())
    u = k.upper()
    if u.startswith("F") and u[1:].isdigit():
        n = int(u[1:])
        if 1 <= n <= 24:
            return 0x70 + n - 1
    return VK_EXTRA.get(k) or VK_EXTRA.get(u) or 0


def parse_hotkey(spec):
    """'Ctrl+Alt+U' -> (mods, vk)；无效返回 (0, 0)。"""
    parts = [x.strip() for x in (spec or "").split("+") if x.strip()]
    mods, key = 0, None
    for p in parts:
        pl = p.lower()
        if pl in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif pl == "alt":
            mods |= MOD_ALT
        elif pl == "shift":
            mods |= MOD_SHIFT
        elif pl in ("win", "meta"):
            mods |= MOD_WIN
        else:
            key = p
    if not key:
        return (0, 0)
    vk = vk_of(key)
    return (mods, vk) if (mods and vk) else (0, 0)


def spec_from_event(e):
    """Tk 按键事件 -> 'Ctrl+Alt+U'；不合规返回 ''。"""
    mods = []
    st = int(getattr(e, "state", 0))
    if st & 0x4:
        mods.append("Ctrl")
    if st & (0x8 | 0x20000):
        mods.append("Alt")
    if st & 0x1:
        mods.append("Shift")
    if st & 0x40:
        mods.append("Win")
    ks = e.keysym
    if ks in ("Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R",
              "Super_L", "Super_R", "Caps_Lock", "Num_Lock"):
        return ""
    if len(ks) == 1:
        key = ks.upper()
    elif ks.startswith("F") and ks[1:].isdigit():
        key = ks.upper()
    elif ks in VK_EXTRA:
        key = ks
    else:
        return ""
    if not mods:
        return ""
    if not vk_of(key):
        return ""
    return "+".join(mods + [key])


def icon_image(size=64, color=(47, 111, 237, 255)):
    """极简线条 U 盘 + 对勾，透明底。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    w = max(2, int(round(size * 0.055)))
    c = color
    # 数据线接口
    d.rounded_rectangle([size * 0.35, size * 0.08, size * 0.65, size * 0.22],
                        radius=size * 0.03, outline=c, width=w)
    # 两个小触点
    d.rectangle([size * 0.42, size * 0.135, size * 0.46, size * 0.165], fill=c)
    d.rectangle([size * 0.54, size * 0.135, size * 0.58, size * 0.165], fill=c)
    # 机身
    d.rounded_rectangle([size * 0.24, size * 0.22, size * 0.76, size * 0.80],
                        radius=size * 0.07, outline=c, width=w)
    # 对勾
    d.line([(size * 0.58, size * 0.62), (size * 0.68, size * 0.73),
            (size * 0.90, size * 0.44)], fill=c, width=w, joint="curve")
    return img


def icon_file():
    """把极简图标写到本地，供托盘和窗口共用。"""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "icon.png")
    img = icon_image(96, (47, 111, 237, 255))
    if img is not None:
        try:
            img.save(p)
        except Exception:
            return ""
    return p if os.path.isfile(p) else ""


_SCAN_PROMPT_WORDS = ("扫描并修复", "扫描并修復", "scan and fix", "scan and repair")
_CONTINUE_WORDS = ("不要扫描", "不扫描", "continue, but don't scan",
                   "continue without scanning")


def _pick_continue_button(children):
    """children: [(hwnd, class, text)] -> 该点的「继续，但不要扫描」按钮 hwnd，没有就 None。"""
    buttons = [(ch, text or "") for ch, cls, text in children if cls == "Button"]
    # 1) 明确的「不扫描」字样
    for ch, text in buttons:
        low = text.lower()
        if any(w.lower() in low for w in _CONTINUE_WORDS):
            return ch
    # 2) 退一步：带「继续 / continue」且不含「扫描并修复」的按钮
    for ch, text in buttons:
        low = text.lower()
        if any(w in low for w in ("继续", "continue")) and \
                not any(w.lower() in low for w in _SCAN_PROMPT_WORDS):
            return ch
    return None


def _wnd_text(hwnd, size=512):
    buf = ctypes.create_unicode_buffer(size)
    user32.GetWindowTextW(hwnd, buf, size)
    return buf.value


def _wnd_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def dismiss_scan_prompt() -> int:
    """关掉 Windows 的「要扫描并修复 X 盘吗？」弹窗（等同点「继续，但不要扫描」）。
    返回关掉的个数。只认 #32770 对话框 + 带关键字，不会误伤别的窗口。"""
    hits = []
    proto = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def on_top(h, _l):
        try:
            if not user32.IsWindowVisible(h) or _wnd_class(h) != "#32770":
                return True
            kids = []

            def on_child(ch, _l2):
                kids.append((ch, _wnd_class(ch), _wnd_text(ch)))
                return True

            user32.EnumChildWindows(h, proto(on_child), 0)
            joined = " ".join(t for _c, _k, t in kids).lower()
            if not any(w.lower() in joined for w in _SCAN_PROMPT_WORDS):
                return True
            btn = _pick_continue_button(kids)
            if btn:
                user32.PostMessageW(btn, 0x00F5, 0, 0)         # BM_CLICK
            else:
                user32.PostMessageW(h, 0x0010, 0, 0)           # WM_CLOSE
            hits.append(h)
        except Exception:
            pass
        return True

    user32.EnumWindows(proto(on_top), 0)
    return len(hits)


def ellipsize(text, max_chars):
    if len(text) <= max_chars:
        return text
    return text[:max(0, max_chars - 1)] + "…"


# ------------------------------------------------------------------ 视图
class BaseView:
    """所有视图共用：画布、命中区、悬浮、点击。"""

    def __init__(self, parent, app, width, height, scale):
        self.app = app
        self.s = scale
        self.w = width
        self.h = height
        self.cv = tk.Canvas(parent, width=width, height=height, bd=0,
                            highlightthickness=0, bg=app.theme["bg"])
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Double-1>", self.on_click)
        self.cv.bind("<Button-3>", lambda e: app.popup(e, settings=False))
        self.cv.bind("<Motion>", self.on_motion)
        self.cv.bind("<Leave>", lambda e: self.hover_clear())
        self.hits = []           # [(x1,y1,x2,y2, item)]
        self.hover_item = None

    def px(self, v):
        return v * self.s

    def font(self, size, bold=False):
        px = max(8, int(round(size * self.s)))
        return (FONT, -px, "bold") if bold else (FONT, -px)

    # -- 交互
    def item_at(self, x, y):
        for (x1, y1, x2, y2, it) in self.hits:
            if x1 <= x <= x2 and y1 <= y <= y2:
                return it
        return None

    def on_motion(self, e):
        it = self.item_at(e.x, e.y)
        if it is not self.hover_item:
            self.hover_item = it
            self.app.set_hover_info(it)
            self.draw(self.app.items, self.app.used)

    def hover_clear(self):
        if self.hover_item is not None:
            self.hover_item = None
            self.app.set_hover_info(None)
            self.draw(self.app.items, self.app.used)

    def on_click(self, e):
        it = self.item_at(e.x, e.y)
        if it and self.app.current:
            self.app.open_item(it)

    def draw_loading(self, phase):
        """插入 U 盘后的读取提示：不定进度条 + 已读/总数。"""
        cv, t, app = self.cv, self.app.theme, self.app
        cv.delete("all")
        self.hits = []
        w, h = self.w, self.h
        cv.create_text(w / 2, h / 2 - self.px(18), text="正在读取 U 盘…",
                       fill=t["text"], font=self.font(11, True))
        bw = min(w * 0.62, self.px(240))
        bx, by = (w - bw) / 2, h / 2 + self.px(4)
        bar_h = max(3, self.px(4))
        round_rect(cv, bx, by, bx + bw, by + bar_h, bar_h / 2, fill=t["track"], outline="")
        seg = bw * 0.30
        pos = (phase % 40) / 40.0
        x1 = bx + (bw - seg) * pos
        round_rect(cv, x1, by, x1 + seg, by + bar_h, bar_h / 2,
                   fill=t["accent"], outline="")
        tip = "已读取 %d / %d 项" % (app.scan_done, app.scan_total) if app.scan_total else "扫描一级目录…"
        cv.create_text(w / 2, h / 2 + self.px(24), text=tip,
                       fill=t["muted"], font=self.font(9))

    def draw(self, items, used):
        raise NotImplementedError


class TreemapView(BaseView):
    def draw(self, items, used):
        cv, t = self.cv, self.app.theme
        cv.delete("all")
        self.hits = []
        items = [i for i in items if i["size"] > 0]
        if not items:
            cv.create_text(self.w / 2, self.h / 2, text="暂无数据",
                           fill=t["muted"], font=self.font(10))
            return
        rects = squarify([i["size"] for i in items], 0, 0, self.w, self.h)
        area_total = float(sum(i["size"] for i in items)) or 1.0
        acc = 0.0
        for idx, (it, (x, y, rw, rh)) in enumerate(zip(items, rects)):
            cum = acc / area_total
            acc += it["size"]
            if rw < 1 or rh < 1:
                continue
            color = pick_color(t, idx, len(items), cum)
            if it is self.hover_item:
                color = t["accent"]
            fg = text_on(color)
            cv.create_rectangle(x, y, x + rw, y + rh, fill=color,
                                outline=t["bg"], width=1)
            self.hits.append((x, y, x + rw, y + rh, it))
            if rw < 44 or rh < 18:
                continue
            pad = 5
            max_chars = max(2, int((rw - pad * 2) / (6.2 * self.s)))
            name = ellipsize(it["name"], max_chars)
            if rh >= 34:
                fs = 9.5 if rw > 90 else 8.5
                cv.create_text(x + pad, y + pad, text=name, anchor="nw",
                               fill=fg, font=self.font(fs, True))
                cv.create_text(x + pad, y + pad + self.px(fs + 3),
                               text=human(it["size"]), anchor="nw",
                               fill=fg, font=self.font(8))
            else:
                cv.create_text(x + pad, y + rh / 2, text=name, anchor="w",
                               fill=fg, font=self.font(8, True))



class BarsView(BaseView):
    def draw(self, items, used):
        cv, t = self.cv, self.app.theme
        cv.delete("all")
        self.hits = []
        top = [i for i in items if i["size"] > 0]
        if not top:
            cv.create_text(self.w / 2, self.h / 2, text="暂无数据",
                           fill=t["muted"], font=self.font(10))
            return
        row_h = self.px(26)
        rows = max(1, int(self.h // row_h))
        if len(top) > rows:
            rows = max(1, int((self.h - self.px(16)) // row_h))
        maxv = max(i["size"] for i in top) or 1
        bar_x1 = self.px(96)
        bar_x2 = self.w - self.px(62)
        for idx, it in enumerate(top[:rows]):
            y = idx * row_h
            if it is self.hover_item:
                cv.create_rectangle(0, y, self.w, y + row_h, fill=t["card"], outline="")
            self.hits.append((0, y, self.w, y + row_h, it))
            name = ellipsize(it["name"], max(3, int(self.px(84) / (7.4 * self.s))))
            cv.create_text(self.px(8), y + row_h / 2, text=name, anchor="w",
                           fill=t["text"], font=self.font(9))
            cv.create_rectangle(bar_x1, y + row_h * 0.34, bar_x2, y + row_h * 0.66,
                                fill=t["track"], outline="")
            w = (bar_x2 - bar_x1) * (it["size"] / maxv)
            cv.create_rectangle(bar_x1, y + row_h * 0.34, bar_x1 + max(2, w),
                                y + row_h * 0.66,
                                fill=pick_color(t, idx, len(top)), outline="")
            cv.create_text(self.w - self.px(8), y + row_h / 2, text=human(it["size"]),
                           anchor="e", fill=t["muted"], font=self.font(8.5))
        if len(top) > rows:
            cv.create_text(self.w - self.px(8), self.h - self.px(6),
                           text="另有 %d 项未显示" % (len(top) - rows), anchor="se",
                           fill=t["muted"], font=self.font(8))


class ListView(BaseView):
    def draw(self, items, used):
        cv, t = self.cv, self.app.theme
        cv.delete("all")
        self.hits = []
        top = [i for i in items if i["size"] > 0]
        if not top:
            cv.create_text(self.w / 2, self.h / 2, text="暂无数据",
                           fill=t["muted"], font=self.font(10))
            return
        row_h = self.px(30)
        rows = max(1, int(self.h // row_h))
        if len(top) > rows:
            rows = max(1, int((self.h - self.px(16)) // row_h))
        for idx, it in enumerate(top[:rows]):
            y = idx * row_h
            if it is self.hover_item:
                cv.create_rectangle(0, y, self.w, y + row_h, fill=t["card"], outline="")
            self.hits.append((0, y, self.w, y + row_h, it))
            name = ellipsize(it["name"], max(3, int(self.px(150) / (7.6 * self.s))))
            cv.create_text(self.px(8), y + self.px(9), text=name, anchor="nw",
                           fill=t["text"], font=self.font(9))
            cv.create_text(self.px(8), y + self.px(21), text=human(it["size"]), anchor="nw",
                           fill=t["muted"], font=self.font(8))
            pct = it["size"] / used * 100 if used else 0
            cv.create_text(self.w - self.px(8), y + row_h / 2, text="%.1f%%" % pct,
                           anchor="e", fill=t["muted"], font=self.font(9))
            cv.create_rectangle(self.w - self.px(52), y + row_h / 2 + self.px(6),
                                self.w - self.px(8), y + row_h / 2 + self.px(9),
                                fill=t["track"], outline="")
            cv.create_rectangle(self.w - self.px(52), y + row_h / 2 + self.px(6),
                                self.w - self.px(52) + (self.px(44) * pct / 100.0),
                                y + row_h / 2 + self.px(9),
                                fill=pick_color(t, idx, len(top)), outline="")
        if len(top) > rows:
            cv.create_text(self.w - self.px(8), self.h - self.px(6),
                           text="另有 %d 项未显示" % (len(top) - rows), anchor="se",
                           fill=t["muted"], font=self.font(8))


class CardsView(BaseView):
    def draw(self, items, used):
        cv, t = self.cv, self.app.theme
        cv.delete("all")
        self.hits = []
        top = [i for i in items if i["size"] > 0][:4]
        gap = self.px(9)
        cw = (self.w - gap) / 2
        ch = (self.h - gap) / 2
        for idx in range(4):
            x = (idx % 2) * (cw + gap)
            y = (idx // 2) * (ch + gap)
            if idx >= len(top):
                round_rect(cv, x, y, x + cw, y + ch, self.px(12),
                           fill=t["card"], outline=t["edge"])
                continue
            it = top[idx]
            self.hits.append((x, y, x + cw, y + ch, it))
            fill = t["accent"] if it is self.hover_item else t["card"]
            round_rect(cv, x, y, x + cw, y + ch, self.px(12), fill=fill, outline=t["edge"])
            cv.create_polygon([x + self.px(13), y + self.px(16),
                               x + self.px(22), y + self.px(16),
                               x + self.px(25), y + self.px(12),
                               x + self.px(35), y + self.px(12),
                               x + self.px(35), y + self.px(29),
                               x + self.px(13), y + self.px(29)],
                              fill=pick_color(t, idx, len(top)), outline="")
            cv.create_text(x + self.px(12), y + self.px(40),
                           text=ellipsize(it["name"], max(3, int(self.px(cw - 24) / (7.6 * self.s)))),
                           anchor="nw", fill=t["text"], font=self.font(10, True))
            cv.create_text(x + self.px(12), y + ch - self.px(56), text=human(it["size"]),
                           anchor="nw", fill=t["text"], font=self.font(14, True))
            pct = it["size"] / used * 100 if used else 0
            cv.create_text(x + cw - self.px(12), y + ch - self.px(38),
                           text="%.0f%%" % pct, anchor="e",
                           fill=t["muted"], font=self.font(9))
            bx1, bx2, by = x + self.px(12), x + cw - self.px(12), y + ch - self.px(16)
            round_rect(cv, bx1, by, bx2, by + self.px(4), self.px(2),
                       fill=t["track"], outline="")
            round_rect(cv, bx1, by, max(bx1 + self.px(4), bx1 + (bx2 - bx1) * pct / 100.0),
                       by + self.px(4), self.px(2),
                       fill=pick_color(t, idx, len(top)), outline="")


VIEWS = {"treemap": TreemapView, "bars": BarsView, "list": ListView, "cards": CardsView}


# ------------------------------------------------------------------ 主窗
class _WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", ctypes.c_uint), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class App(tk.Tk):
    # ---------------------------------------------------------- 热键窗口
    def _init_hotkey_window(self):
        """消息专用窗口：Tk 会重建顶层窗口，热键不能绑在它上面。"""
        self._hk_hwnd = None
        self._hotkey_pending = False
        try:
            hinst = kernel32.GetModuleHandleW(None)
            proto = ctypes.WINFUNCTYPE(ctypes.c_longlong, wt.HWND, ctypes.c_uint,
                                       wt.WPARAM, wt.LPARAM)
            self._wndproc = proto(self._on_hotkey_msg)
            wc = _WNDCLASSW()
            wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
            wc.hInstance = hinst
            wc.lpszClassName = "USBCardHotkeyWnd"
            user32.RegisterClassW(ctypes.byref(wc))
            self._hk_hwnd = user32.CreateWindowExW(
                0x80000000, "USBCardHotkeyWnd", "usbcard-hotkey", 0, 0, 0, 0, 0,
                None, None, hinst, None)   # WS_POPUP，不显示，只收 WM_HOTKEY
        except Exception:
            self._hk_hwnd = None

    def _on_hotkey_msg(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_HOTKEY and int(wparam) == HOTKEY_ID:
                self._hotkey_pending = True
        except Exception:
            pass
        try:
            lp = int(lparam)
            if lp >= (1 << 63):
                lp -= (1 << 64)
            user32.DefWindowProcW.argtypes = [wt.HWND, ctypes.c_uint,
                                              ctypes.c_size_t, ctypes.c_ssize_t]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t
            return user32.DefWindowProcW(hwnd, msg, wparam, lp)
        except Exception:
            return 0

    def __init__(self):
        super().__init__()
        self.cfg = Config()
        self.theme = self._theme()
        self.dpi = self._dpi_scale()

        self.current = None
        self.items = []
        self.total = 0
        self.used = 1
        self.cache_time = 0
        self.scanning = False
        self._stop = False
        self.q = queue.Queue()
        self._last_key = None
        self.hover_info = None
        self.settings_win = None
        self.tray = None
        self._visible = False
        self._loading = False
        self._phase = 0
        self._load_job = None
        self.scan_done = 0
        self.scan_total = 0

        self.overrideredirect(True)
        self.configure(bg=self.theme["bg"])
        self.title(APP_TITLE)
        self.withdraw()          # 先藏起来，探到 U 盘再显示

        self._build()
        self._place_window()
        self._init_hotkey_window()
        self._register_hotkey()
        if not self.cfg["always_bottom"]:
            self.attributes("-topmost", True)
        self._ensure_autostart()
        self._apply_autoplay()
        self._start_tray()
        self._start_scan_prompt_guard()

        self.after(100, self._watch)
        self.after(400, self._loop_bottom)
        self.after(150, self._drain)
        self.after(1500, self._first_run_hint)
        self._poll_hotkey()

    def _apply_autoplay(self):
        try:
            if self.cfg["hide_autoplay"]:
                apply_autoplay_off(self.cfg)
            else:
                restore_autoplay(self.cfg)
        except Exception:
            pass

    def _start_scan_prompt_guard(self):
        """后台盯着 Windows 的「要扫描并修复 X 盘吗？」弹窗，自动点掉。"""

        def loop():
            while True:
                try:
                    if self.cfg["hide_scan_prompt"]:
                        dismiss_scan_prompt()
                except Exception:
                    pass
                time.sleep(0.8)

        threading.Thread(target=loop, daemon=True).start()

    def _first_run_hint(self):
        """手动启动又没插盘时，用托盘气泡说一声，别让人以为没打开。"""
        if "--manual" not in sys.argv or self.current is not None:
            return
        try:
            if self.tray:
                self.tray.notify("已启动，插上 U 盘就会显示在桌面上。", APP_TITLE)
        except Exception:
            pass

    # ---------------------------------------------------------- 尺寸
    def _theme(self):
        name = self.cfg["theme"]
        t = dict(THEMES.get(name, THEMES["dark"]))
        if name == "custom":
            c = self.cfg["accent_color"] or "#2f6fed"
            t["base"] = c
            t["accent"] = c
        return t

    def _dpi_scale(self):
        try:
            return max(1.0, user32.GetDpiForSystem() / 96.0)
        except Exception:
            return 1.0

    def metrics(self):
        s = self.dpi * float(self.cfg["scale"])
        preset = PRESETS.get(self.cfg["preset"], PRESETS["treemap"])
        head = int(30 * s)
        w = int(preset["w"] * s)
        h = int(preset["h"] * s)
        return w, h, head, s

    # ---------------------------------------------------------- UI
    def _build(self):
        t = self.theme
        w, h, head, s = self.metrics()
        self.scale = s
        self.head_h = head
        self.win_w, self.win_h = w, h + head

        self.head = tk.Canvas(self, width=w, height=head, bd=0,
                              highlightthickness=0, bg=t["head"])
        self.head.pack(fill="x")
        self.head.bind("<Button-3>", lambda e: self.popup(e, settings=True))

        body = tk.Frame(self, bg=t["bg"])
        body.pack(fill="both", expand=True)
        self.view = VIEWS.get(self.cfg["preset"], TreemapView)(body, self, w, h, s)
        self.geometry("%dx%d" % (self.win_w, self.win_h))

    def rebuild(self):
        for child in list(self.children.values()):
            if child is getattr(self, "settings_win", None):
                continue
            child.destroy()
        self.theme = self._theme()
        self.configure(bg=self.theme["bg"])
        self._build()
        self._place_window()
        self.render()
        try:
            self.attributes("-topmost", not self.cfg["always_bottom"])
        except Exception:
            pass

    def _place_window(self):
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        m = int(self.cfg["margin"] * self.dpi)
        corner = self.cfg["corner"]
        w, h = self.win_w, self.win_h
        x = sw - w - m if corner.endswith("right") else m
        y = m if corner.startswith("top") else sh - h - m - int(48 * self.dpi)
        self.geometry("%dx%d+%d+%d" % (w, h, max(0, x), max(0, y)))

    # ---------------------------------------------------------- 桌面层
    def _hwnd(self):
        f = self.frame()
        return int(f, 16) if isinstance(f, str) else int(f)

    def _push_bottom(self):
        if not self.cfg["always_bottom"]:
            return
        try:
            user32.SetWindowPos(self._hwnd(), HWND_BOTTOM, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        except Exception:
            pass

    def _loop_bottom(self):
        if self._visible:
            self._push_bottom()
        self.after(1500, self._loop_bottom)

    # ---------------------------------------------------------- 热键
    def _register_hotkey(self):
        self.hotkey_ok = False
        self._unregister_hotkey()
        mods, vk = parse_hotkey(self.cfg["hotkey_spec"])
        if not (mods and vk):
            return
        try:
            hwnd = self._hk_hwnd if self._hk_hwnd else None
            self.hotkey_ok = bool(user32.RegisterHotKey(
                hwnd, HOTKEY_ID, mods | MOD_NOREPEAT, vk))
        except Exception:
            self.hotkey_ok = False

    def _unregister_hotkey(self):
        try:
            user32.UnregisterHotKey(self._hk_hwnd if self._hk_hwnd else None, HOTKEY_ID)
        except Exception:
            pass

    def _re_register_hotkey(self):
        self._register_hotkey()
        return self.hotkey_ok

    def _poll_hotkey(self):
        if self._hotkey_pending:
            self._hotkey_pending = False
            try:
                self.open_drive()
            except Exception:
                pass
        self.after(90, self._poll_hotkey)

    def open_drive(self):
        if self.current:
            try:
                os.startfile(self.current[0])
                return
            except Exception:
                pass
        self.refresh_drive(force=True)

    def open_item(self, it):
        if not self.current:
            return
        path = os.path.join(self.current[0], it["name"])
        try:
            os.startfile(path)
        except Exception:
            try:
                os.startfile(os.path.dirname(path))
            except Exception:
                pass

    # ---------------------------------------------------------- 数据
    def _watch(self):
        try:
            self.refresh_drive()
        except Exception:
            pass
        self.after(3000, self._watch)

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "scan":
                    self._scan_done(*payload)
                elif kind == "prog":
                    self.scan_done, self.scan_total = payload
        except Exception:
            pass
        self.after(150, self._drain)

    def _sync_visibility(self):
        """有 U 盘才显示浮窗；拔掉就收起来。"""
        has = self.current is not None
        if has and not self._visible:
            self._visible = True
            self.deiconify()
            self._place_window()
            self._push_bottom()
        elif not has and self._visible:
            self._visible = False
            self.withdraw()

    def refresh_drive(self, force=False):
        d = pick_drive(self.cfg)
        self.current = d
        if d is None:
            self.items, self.total, self.used, self.cache_time = [], 0, 1, 0
            self.scanning = False
            self._stop = True        # 让还在跑的扫描线程早点收工
            self._stop_loading()
            self._sync_visibility()
            return
        self._sync_visibility()
        key = (d[0], d[2])
        changed = key != self._last_key
        self._last_key = key
        cached = read_cache(d[0])
        if force or (changed and not cached):
            self.start_scan()
        elif cached:
            self.items = cached["items"]
            self.total = cached.get("total") or sum(i["size"] for i in self.items)
            self.used = sum(i["size"] for i in self.items) or 1
            self.cache_time = cached.get("scanned", 0)
            self.scanning = False
            self._stop_loading()
            self.render()
        else:
            self.render()

    def start_scan(self):
        if self.scanning or not self.current:
            return
        self.scanning = True
        self._stop = False
        self.scan_done = 0
        self.scan_total = 0
        root, label = self.current[0], self.current[2]
        self._start_loading()

        def work():
            items, total = scan_drive(root, lambda: self._stop,
                                      lambda done, n: self.q.put(("prog", (done, n))))
            write_cache(root, label, items, total)
            self.q.put(("scan", (items, total)))

        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------- 读取中的动画
    def _start_loading(self):
        self._loading = True
        self._phase = 0
        if getattr(self, "_load_job", None):
            try:
                self.after_cancel(self._load_job)
            except Exception:
                pass
        self._tick_loading()

    def _stop_loading(self):
        self._loading = False
        if getattr(self, "_load_job", None):
            try:
                self.after_cancel(self._load_job)
            except Exception:
                pass
            self._load_job = None

    def _tick_loading(self):
        if not self._loading:
            return
        try:
            self.draw_header()
            self.view.draw_loading(self._phase)
        except Exception:
            pass
        self._phase = (self._phase + 1) % 40
        self._load_job = self.after(70, self._tick_loading)

    def _scan_done(self, items, total):
        self.scanning = False
        self._stop_loading()
        if self.current is None:      # 扫完前盘已经拔了
            return
        self.items = items
        self.total = total
        self.used = sum(i["size"] for i in items) or 1
        self.cache_time = int(time.time())
        self.render()

    # ---------------------------------------------------------- 渲染
    def set_hover_info(self, it):
        self.hover_info = it
        self.draw_header()

    def draw_header(self):
        cv, t, s = self.head, self.theme, self.dpi
        cv.delete("all")
        left, right = "未检测到 U 盘", "插上自动出现"
        if self.current:
            root, _t, label, total, _free = self.current
            left = "%s %s" % (root[:2], label or "U盘")
            right = "%s / %s" % (human(self.used), human(total))
            if self.scanning:
                right = "读取中… %d/%d" % (self.scan_done, self.scan_total) if self.scan_total else "读取中…"
            elif self.cache_time:
                ago = max(0, int(time.time() - self.cache_time))
                if ago < 90:
                    right += " · 刚刚"
                elif ago < 3600:
                    right += " · %d 分钟前" % (ago // 60)
                elif ago < 86400:
                    right += " · %d 小时前" % (ago // 3600)
                else:
                    right += " · %d 天前" % (ago // 86400)
        if self.hover_info:
            it = self.hover_info
            pct = it["size"] / self.used * 100 if self.used else 0
            right = "%s · %s · %.1f%%" % (ellipsize(it["name"], 18),
                                          human(it["size"]), pct)
        cv.create_text(int(14 * s), self.head_h / 2, text=left, anchor="w",
                       fill=t["text"], font=(FONT, -max(8, int(11 * s)), "bold"))
        cv.create_text(self.win_w - int(14 * s), self.head_h / 2, text=right, anchor="e",
                       fill=t["muted"], font=(FONT, -max(8, int(9 * s))))

    def render(self):
        self.draw_header()
        if not self.current:
            self.view.draw([], 1)
            return
        if self.scanning:
            self.view.draw_loading(self._phase)
            return
        self.view.draw(self.items, self.used)

    # ---------------------------------------------------------- 菜单
    def popup(self, event, settings=False):
        t = self.theme
        m = tk.Menu(self, tearoff=0, bg=t["card"], fg=t["text"],
                    activebackground=t["accent"], activeforeground="#ffffff",
                    bd=0, font=(FONT, 9))
        m.add_command(label="打开 U 盘  (%s)" % (self.cfg["hotkey_spec"] or "未设快捷键"),
                      command=self.open_drive)
        m.add_command(label="重新扫描体积", command=lambda: self.refresh_drive(force=True))
        m.add_separator()
        m.add_command(label="设置…", command=self.open_settings)
        m.add_separator()
        m.add_command(label="退出", command=self.quit_app)
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            m.grab_release()

    # ---------------------------------------------------------- 设置窗
    def open_settings(self):
        if self.settings_win and self.settings_win.winfo_exists():
            self.settings_win.deiconify()
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        SettingsWindow(self)

    # ---------------------------------------------------------- 托盘
    def _start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except Exception:
            return
        t = self.theme
        base = t.get("base") or t["accent"]
        try:
            rgb = tuple(int(base[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
        except Exception:
            rgb = (47, 111, 237, 255)
        img = icon_image(64, rgb)
        if img is None:
            return
        menu = pystray.Menu(
            pystray.MenuItem("打开 U 盘", lambda: self.after(0, self.open_drive), default=True),
            pystray.MenuItem("显示/隐藏卡片", lambda: self.after(0, self.toggle_visible)),
            pystray.MenuItem("设置…", lambda: self.after(0, self.open_settings)),
            pystray.MenuItem("重新扫描", lambda: self.after(0, lambda: self.refresh_drive(force=True))),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", lambda: self.after(0, self.quit_app)),
        )
        self.tray = pystray.Icon("usb_card", img, APP_TITLE, menu)

        def run():
            try:
                self.tray.run()
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    def toggle_visible(self):
        if self.current is None:
            from tkinter import messagebox
            messagebox.showinfo(APP_TITLE, "当前没有检测到 U 盘，插上后会自动出现。")
            return
        if self._visible:
            self._visible = False
            self.withdraw()
        else:
            self._visible = True
            self.deiconify()
            self._push_bottom()

    # ---------------------------------------------------------- 自启
    def _run_key(self):
        return r"Software\Microsoft\Windows\CurrentVersion\Run"

    def is_autostart(self) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._run_key()) as k:
                winreg.QueryValueEx(k, APP_NAME)
                return True
        except Exception:
            return False

    def _write_autostart(self, on: bool) -> bool:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._run_key(), 0,
                                winreg.KEY_SET_VALUE) as k:
                if on:
                    winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, self._launch_command())
                else:
                    try:
                        winreg.DeleteValue(k, APP_NAME)
                    except FileNotFoundError:
                        pass
            return True
        except Exception:
            return False

    def _ensure_autostart(self):
        if not self.cfg.existed:
            if self.cfg["autostart"] and not self.is_autostart():
                self._write_autostart(True)
        elif not self.cfg["autostart"] and self.is_autostart():
            self._write_autostart(False)

    def _launch_command(self) -> str:
        if getattr(sys, "frozen", False):      # 打包成 exe 之后
            return '"%s"' % sys.executable
        exe = sys.executable
        if exe.lower().endswith("python.exe"):
            p = exe[:-10] + "pythonw.exe"
            if os.path.isfile(p):
                exe = p
        return '"%s" "%s"' % (exe, os.path.abspath(__file__))

    # ---------------------------------------------------------- 退出
    def quit_app(self):
        self._stop = True
        self._unregister_hotkey()
        try:
            if self.tray:
                self.tray.stop()
        except Exception:
            pass
        self.destroy()


# ------------------------------------------------------------------ 设置
class Segmented(tk.Frame):
    """扁平分段选择器：选中项直接填主色，跟着主题走。"""

    def __init__(self, master, app, options, var):
        t, s = app.theme, app.dpi
        super().__init__(master, bg=t["bg"])
        self.t, self.s, self.var = t, s, var
        self.cells = []
        for val, lab in options:
            lb = tk.Label(self, text=lab, bg=t["card"], fg=t["text"],
                          font=(FONT, -max(9, int(10.5 * s))),
                          padx=int(13 * s), pady=int(5 * s), cursor="hand2")
            lb.pack(side="left", padx=(0, int(6 * s)))
            lb.bind("<Button-1>", lambda e, v=val: self.var.set(v))
            self.cells.append((val, lb))
        try:
            var.trace_add("write", lambda *a: self.refresh())
        except Exception:
            pass
        self.refresh()

    def refresh(self):
        t, cur = self.t, self.var.get()
        for val, lb in self.cells:
            if val == cur:
                lb.configure(bg=t["accent"], fg=text_on(t["accent"]))
            else:
                lb.configure(bg=t["card"], fg=t["text"])


class SettingsWindow(tk.Toplevel):
    def __init__(self, app: App):
        super().__init__(app)
        self.app = app
        self.title("USB 卡片 · 设置")
        self.resizable(True, True)
        self.configure(bg=app.theme["bg"])
        s = app.dpi
        app.settings_win = self
        self._cap_job = None
        self._build()
        self.update_idletasks()
        w = max(int(455 * s), self.winfo_reqwidth())
        h = max(int(300 * s), self.winfo_reqheight())
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        x = app.winfo_rootx() + int(30 * s)
        y = max(int(10 * s), app.winfo_rooty() - int(40 * s))
        if x + w > sw - int(10 * s):
            x = max(int(10 * s), sw - w - int(10 * s))
        if y + h > sh - int(50 * s):
            y = max(int(10 * s), sh - h - int(50 * s))
        self.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.minsize(int(430 * s), int(290 * s))
        self.protocol("WM_DELETE_WINDOW", self.close)

    # ------------------------------------------------------------------
    def _build(self):
        app, t, s = self.app, self.app.theme, self.app.dpi
        pad = int(14 * s)
        frm = tk.Frame(self, bg=t["bg"], padx=pad, pady=pad)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(0, weight=0, minsize=int(58 * s))
        frm.columnconfigure(1, weight=1)

        def lab(text, row, top=None):
            tk.Label(frm, text=text, bg=t["bg"], fg=t["muted"],
                     font=(FONT, -max(9, int(10.5 * s)), "bold")
                     ).grid(row=row, column=0, sticky="w",
                            pady=(int((top if top is not None else 8) * s), 2))

        # ---------------- 预设（一排四个）
        lab("显示预设", 0)
        pf = tk.Frame(frm, bg=t["bg"])
        pf.grid(row=1, column=0, columnspan=2, sticky="ew")
        for i in range(4):
            pf.columnconfigure(i, weight=1)
        self.preset_var = tk.StringVar(value=app.cfg["preset"])
        self.preset_cards = {}
        for idx, (key, spec) in enumerate(PRESETS.items()):
            box = tk.Frame(pf, bg=t["card"], highlightthickness=2,
                           highlightbackground=t["card"], cursor="hand2")
            box.grid(row=0, column=idx, padx=int(3 * s), sticky="nsew")
            box.columnconfigure(0, weight=1)
            cv = tk.Canvas(box, width=int(86 * s), height=int(42 * s), bg=t["card"],
                           bd=0, highlightthickness=0)
            cv.grid(row=0, column=0, padx=int(6 * s), pady=(int(7 * s), int(3 * s)),
                    sticky="ew")
            self._mini_preview(cv, key, t, s)
            tk.Label(box, text=spec["label"], bg=t["card"], fg=t["text"],
                     font=(FONT, -max(9, int(10.5 * s)), "bold"), anchor="w"
                     ).grid(row=1, column=0, sticky="w", padx=int(8 * s))
            tk.Label(box, text=spec["desc"], bg=t["card"], fg=t["muted"],
                     font=(FONT, -max(8, int(8.5 * s))), anchor="w"
                     ).grid(row=2, column=0, sticky="w", padx=int(8 * s),
                            pady=(0, int(8 * s)))
            for w in box.winfo_children() + [box]:
                w.bind("<Button-1>", lambda e, k=key: self.preset_var.set(k))
            self.preset_cards[key] = box
        self.preset_var.trace_add("write", lambda *a: self._style_presets())
        self._style_presets()

        # ---------------- 主题
        lab("主题", 2, 10)
        self.theme_var = tk.StringVar(value=app.cfg["theme"])
        Segmented(frm, app, [("dark", "深色"), ("light", "浅色"),
                             ("mono", "黑灰白"), ("custom", "纯色")],
                  self.theme_var).grid(row=2, column=1, sticky="w", pady=(int(10 * s), 2))

        # ---------------- 配色
        lab("配色", 3)
        cbox = tk.Frame(frm, bg=t["bg"])
        cbox.grid(row=3, column=1, sticky="w", pady=2)
        self.color_var = tk.StringVar(value=app.cfg["accent_color"])
        self._swatches = []
        sw = int(24 * s)
        for _lab, hexv in COLOR_PRESETS:
            cvs = tk.Canvas(cbox, width=sw, height=sw, bg=t["bg"], bd=0,
                            highlightthickness=0, cursor="hand2")
            cvs.pack(side="left", padx=(0, int(5 * s)))
            cvs.bind("<Button-1>", lambda e, v=hexv: self._pick_color(v))
            self._swatches.append((cvs, hexv))
        plus = tk.Label(cbox, text="＋", bg=t["card"], fg=t["text"],
                        font=(FONT, -max(10, int(12 * s))), width=2,
                        cursor="hand2", bd=0)
        plus.pack(side="left", padx=(int(3 * s), 0))
        plus.bind("<Button-1>", lambda e: self._ask_color())
        self._draw_swatches()

        # ---------------- 位置
        lab("位置", 4)
        self.corner_var = tk.StringVar(value=app.cfg["corner"])
        Segmented(frm, app, [("top-right", "右上"), ("top-left", "左上"),
                             ("bottom-left", "左下"), ("bottom-right", "右下")],
                  self.corner_var).grid(row=4, column=1, sticky="w", pady=2)

        # ---------------- 大小
        lab("大小", 5)
        self.scale_var = tk.DoubleVar(value=float(app.cfg["scale"]))
        sc = tk.Scale(frm, from_=0.7, to=1.8, resolution=0.1, orient="horizontal",
                      variable=self.scale_var, bg=t["bg"], fg=t["text"],
                      highlightthickness=0, troughcolor=t["track"], bd=0,
                      length=int(190 * s), font=(FONT, -max(8, int(9 * s))))
        sc.grid(row=5, column=1, sticky="w")

        # ---------------- 快捷键
        lab("快捷键", 6)
        hbox = tk.Frame(frm, bg=t["bg"])
        hbox.grid(row=6, column=1, sticky="w", pady=2)
        self.hotkey_var = tk.StringVar(value=app.cfg["hotkey_spec"] or "未设置")
        self.btn_hotkey = self._flat_button(hbox, self.hotkey_var.get(),
                                            self._capture_hotkey,
                                            bg=t["card"], fg=t["text"])
        self.btn_hotkey.pack(side="left")
        tk.Label(hbox, text="点一下再按组合键（Esc 取消 / Del 清空）",
                 bg=t["bg"], fg=t["muted"],
                 font=(FONT, -max(8, int(8.5 * s)))).pack(side="left", padx=(int(8 * s), 0))

        # ---------------- 开关
        self.bottom_var = tk.BooleanVar(value=bool(app.cfg["always_bottom"]))
        tk.Checkbutton(frm, text="钉在桌面层（取消则置顶显示）", variable=self.bottom_var,
                       bg=t["bg"], fg=t["text"], selectcolor=t["card"],
                       activebackground=t["bg"], activeforeground=t["text"],
                       font=(FONT, -max(9, int(10 * s))), anchor="w"
                       ).grid(row=7, column=0, columnspan=2, sticky="w",
                              pady=(int(12 * s), 0))

        self.auto_var = tk.BooleanVar(value=app.is_autostart())
        tk.Checkbutton(frm, text="开机自启", variable=self.auto_var,
                       bg=t["bg"], fg=t["text"], selectcolor=t["card"],
                       activebackground=t["bg"], activeforeground=t["text"],
                       font=(FONT, -max(9, int(10 * s))), anchor="w"
                       ).grid(row=8, column=0, columnspan=2, sticky="w")

        self.scanprompt_var = tk.BooleanVar(value=bool(app.cfg["hide_scan_prompt"]))
        tk.Checkbutton(frm, text="自动关掉「扫描并修复 U 盘」弹窗",
                       variable=self.scanprompt_var,
                       bg=t["bg"], fg=t["text"], selectcolor=t["card"],
                       activebackground=t["bg"], activeforeground=t["text"],
                       font=(FONT, -max(9, int(10 * s))), anchor="w"
                       ).grid(row=9, column=0, columnspan=2, sticky="w")

        self.autoplay_var = tk.BooleanVar(value=bool(app.cfg["hide_autoplay"]))
        tk.Checkbutton(frm, text="插入时不让资源管理器自动弹出",
                       variable=self.autoplay_var,
                       bg=t["bg"], fg=t["text"], selectcolor=t["card"],
                       activebackground=t["bg"], activeforeground=t["text"],
                       font=(FONT, -max(9, int(10 * s))), anchor="w"
                       ).grid(row=10, column=0, columnspan=2, sticky="w")

        # ---------------- 按钮
        btns = tk.Frame(frm, bg=t["bg"])
        btns.grid(row=11, column=0, columnspan=2, sticky="e", pady=(int(14 * s), 0))
        self._flat_button(btns, "取消", self.close, bg=t["card"], fg=t["text"],
                          ).pack(side="right", padx=(int(8 * s), 0))
        self._flat_button(btns, "应用", self.apply, bg=t["accent"],
                          fg=text_on(t["accent"])).pack(side="right")

    # ------------------------------------------------------------------
    def _flat_button(self, parent, text, cmd, bg, fg, width=None):
        s = self.app.dpi
        b = tk.Button(parent, text=text, command=cmd, relief="flat", bd=0,
                      bg=bg, fg=fg, activebackground=bg, activeforeground=fg,
                      font=(FONT, -max(9, int(10.5 * s))),
                      padx=int(14 * s), pady=int(5 * s), cursor="hand2",
                      highlightthickness=0)
        if width:
            b.configure(width=width)
        return b

    def _style_presets(self):
        t, cur = self.app.theme, self.preset_var.get()
        for key, box in self.preset_cards.items():
            on = key == cur
            box.configure(highlightbackground=t["accent"] if on else t["card"],
                          highlightcolor=t["accent"] if on else t["card"])

    def _draw_swatches(self):
        sel = (self.color_var.get() or "").lower()
        t = self.app.theme
        for cvs, hexv in self._swatches:
            cvs.delete("all")
            w = int(cvs.winfo_reqwidth())
            cvs.create_rectangle(1, 1, w - 1, w - 1, fill=hexv, outline="")
            if sel == hexv.lower():
                cvs.create_rectangle(3, 3, w - 3, w - 3, outline=text_on(hexv), width=2)
            cvs.create_rectangle(0, 0, w - 1, w - 1, outline=t["edge"], width=1)

    def _pick_color(self, hexv):
        self.color_var.set(hexv)
        self.theme_var.set("custom")
        self._draw_swatches()

    def _ask_color(self):
        from tkinter import colorchooser
        rgb, hexv = colorchooser.askcolor(color=self.color_var.get() or "#2f6fed",
                                          title="选一个纯色")
        if hexv:
            self._pick_color(hexv)

    # ---------------------------------------------------------- 快捷键
    def _capture_hotkey(self):
        self.hotkey_var.set("按下组合键…")
        self.btn_hotkey.configure(fg=self.app.theme["accent"])
        self._pending_capture = True
        self.focus_force()
        self.bind("<KeyPress>", self._on_capture_key)

    def _on_capture_key(self, e):
        if not getattr(self, "_pending_capture", False):
            return
        if e.keysym == "Escape":
            self._end_capture(None)
            return
        if e.keysym in ("Delete", "BackSpace"):
            self._end_capture("")
            return
        spec = spec_from_event(e)
        if not spec:
            return
        self._end_capture(spec)

    def _end_capture(self, spec):
        self._pending_capture = False
        try:
            self.unbind("<KeyPress>")
        except Exception:
            pass
        if spec is None:
            self.hotkey_var.set(self.app.cfg["hotkey_spec"] or "未设置")
        elif spec == "":
            self.hotkey_var.set("")
        else:
            self.hotkey_var.set(spec)
        self.btn_hotkey.configure(text=self.hotkey_var.get() or "未设置",
                                  fg=self.app.theme["text"])

    # ---------------------------------------------------------- 预览图
    def _mini_preview(self, cv, key, t, s):
        w, h = int(104 * s), int(60 * s)
        if key == "treemap":
            rects = squarify([44, 26, 16, 9, 5], 2, 2, w - 4, h - 4)
            for i, (x, y, rw, rh) in enumerate(rects):
                cv.create_rectangle(x, y, x + rw, y + rh, fill=pick_color(t, i, 5),
                                    outline=t["bg"], width=1)
        elif key == "bars":
            for i, v in enumerate([0.95, 0.7, 0.45, 0.25]):
                y = 4 + i * (h - 8) / 4
                cv.create_rectangle(2, y + 3, w - 4, y + 9, fill=t["track"], outline="")
                cv.create_rectangle(2, y + 3, 2 + (w - 4) * v, y + 9,
                                    fill=pick_color(t, i, 5), outline="")
        elif key == "list":
            for i in range(4):
                y = 4 + i * (h - 8) / 4
                cv.create_rectangle(3, y + 4, w - 60, y + 7, fill=t["muted"], outline="")
                cv.create_rectangle(w - 46, y + 4, w - 4, y + 7, fill=t["track"], outline="")
        else:
            gap = 3
            cw, ch = (w - 6 - gap) / 2, (h - 6 - gap) / 2
            for i in range(4):
                x = 3 + (i % 2) * (cw + gap)
                y = 3 + (i // 2) * (ch + gap)
                cv.create_rectangle(x, y, x + cw, y + ch,
                                    fill=pick_color(t, i, 4), outline=t["bg"])

    # ---------------------------------------------------------- 应用
    def apply(self):
        app = self.app
        cfg = app.cfg
        if getattr(self, "_pending_capture", False):
            self._end_capture(None)
        cfg.update(preset=self.preset_var.get(), theme=self.theme_var.get(),
                   accent_color=self.color_var.get(),
                   corner=self.corner_var.get(), scale=round(self.scale_var.get(), 1),
                   always_bottom=bool(self.bottom_var.get()),
                   autostart=bool(self.auto_var.get()),
                   hide_scan_prompt=bool(self.scanprompt_var.get()),
                   hide_autoplay=bool(self.autoplay_var.get()),
                   hotkey_spec=self.hotkey_var.get() if self.hotkey_var.get() not in ("", "未设置") else "")
        if self.auto_var.get() != app.is_autostart():
            app._write_autostart(bool(self.auto_var.get()))
        app._apply_autoplay()
        spec = cfg["hotkey_spec"]
        app.rebuild()
        ok = app._re_register_hotkey()
        self.close()
        if not ok and spec:
            from tkinter import messagebox
            messagebox.showwarning("快捷键没注册上",
                                   "「%s」可能已被别的程序占用，换一个组合再试。" % spec,
                                   parent=app)

    def close(self):
        self.app.settings_win = None
        if getattr(self, "_pending_capture", False):
            self._end_capture(None)
        self.destroy()


# --------------------------------------------------------------- 单实例
def already_running() -> bool:
    kernel32.CreateMutexW(None, False, "Local\\" + APP_NAME + "_MUTEX")
    return ctypes.get_last_error() == 183


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass
    if already_running():
        try:
            user32.MessageBoxW(None,
                               "USB 卡片已经在运行了。\n\n"
                               "如果桌面上看不到卡片，说明现在没插 U 盘——插上就会自动出现。",
                               APP_TITLE, 0x40)
        except Exception:
            pass
        return
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
