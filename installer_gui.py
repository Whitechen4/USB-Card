# -*- coding: utf-8 -*-
"""
USB 卡片 · 安装包
-----------------
把 USB卡片.exe 装到 %LOCALAPPDATA%\\USBCard，创建开始菜单/桌面快捷方式、
可选开机自启，并登记到「应用和功能」里的卸载项。

带参数 --uninstall 时执行卸载。

用 PyInstaller 打包时把 USB卡片.exe 作为数据一起塞进来：
  pyinstaller --onefile --windowed --name "USB卡片-安装包" ^
      --icon icon.ico --add-data "dist/USB卡片.exe;." installer_gui.py
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import tkinter as tk
from tkinter import messagebox

APP_NAME = "USB 卡片"
FOLDER = "USBCard"
EXE_NAME = "USB卡片.exe"
UNINST_NAME = "卸载.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
UNINST_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\USBCard"
FONT = "Microsoft YaHei UI"

BG = "#1b1d21"
CARD = "#26292e"
TEXT = "#e8eaed"
MUTED = "#9aa0a6"
ACCENT = "#2f6fed"


def base_dir() -> str:
    return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), FOLDER)


def app_exe() -> str:
    return os.path.join(base_dir(), EXE_NAME)


def bundled_exe() -> str:
    root = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, EXE_NAME)


def start_menu_dir() -> str:
    return os.path.join(os.environ.get("APPDATA", ""),
                        "Microsoft", "Windows", "Start Menu", "Programs")


def make_shortcut(lnk: str, target: str, workdir: str, desc: str = ""):
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.Description='%s';$s.Save()"
        % (lnk, target, workdir, desc)
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   capture_output=True, creationflags=0x08000000)


def kill_running():
    for image in (EXE_NAME, "pythonw.exe", "python.exe"):
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object { $_.Name -in "
                 "'%s','pythonw.exe','python.exe' -and $_.CommandLine -match "
                 "'usb_card|USB卡片' } | ForEach-Object { Stop-Process -Id $_.ProcessId "
                 "-Force -ErrorAction SilentlyContinue }" % EXE_NAME],
                capture_output=True, creationflags=0x08000000)
        except Exception:
            pass


def set_run_key(on: bool):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "USBCard", 0, winreg.REG_SZ, '"%s"' % app_exe())
        else:
            try:
                winreg.DeleteValue(k, "USBCard")
            except FileNotFoundError:
                pass


def register_uninstall():
    import winreg
    uninst = os.path.join(base_dir(), UNINST_NAME)
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINST_KEY) as k:
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, APP_NAME)
        winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, "1.0")
        winreg.SetValueEx(k, "Publisher", 0, winreg.REG_SZ, "USB Card")
        winreg.SetValueEx(k, "InstallLocation", 0, winreg.REG_SZ, base_dir())
        winreg.SetValueEx(k, "DisplayIcon", 0, winreg.REG_SZ, app_exe())
        winreg.SetValueEx(k, "UninstallString", 0, winreg.REG_SZ, '"%s" --uninstall' % uninst)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


def do_install(desktop_icon: bool, autostart: bool, launch: bool):
    src = bundled_exe()
    if not os.path.isfile(src):
        raise RuntimeError("安装包损坏：找不到内置的 %s" % EXE_NAME)
    target_dir = base_dir()
    os.makedirs(target_dir, exist_ok=True)
    kill_running()

    dst = app_exe()
    shutil.copy2(src, dst)
    # 把自己复制成卸载器
    try:
        me = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
        shutil.copy2(me, os.path.join(target_dir, UNINST_NAME))
    except Exception:
        pass

    sm = start_menu_dir()
    os.makedirs(sm, exist_ok=True)
    lnk = os.path.join(sm, APP_NAME + ".lnk")
    make_shortcut(lnk, dst, target_dir, APP_NAME)
    desk = os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk")
    try:
        if desktop_icon:
            make_shortcut(desk, dst, target_dir, APP_NAME)
        elif os.path.exists(desk):
            os.remove(desk)
    except Exception:
        pass

    set_run_key(autostart)
    register_uninstall()

    if launch:
        subprocess.Popen([dst], cwd=target_dir)


def _restore_autoplay():
    """卸载前把「关闭自动播放」改回的原始值还原，别留下系统副作用。"""
    import json
    import winreg
    items = (
        (r"Software\Microsoft\Windows\CurrentVersion\Explorer\AutoplayHandlers",
         "DisableAutoplay"),
        (r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer",
         "NoDriveTypeAutoRun"),
    )
    cfg_path = os.path.join(base_dir(), "config.json")
    try:
        cfg = json.load(open(cfg_path, encoding="utf-8-sig"))
    except Exception:
        return
    backup = cfg.get("autoplay_backup")
    if not isinstance(backup, dict):
        return
    for key, name in items:
        old = backup.get(name)
        try:
            if old is None:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0,
                                    winreg.KEY_SET_VALUE) as k:
                    winreg.DeleteValue(k, name)
            else:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
                    winreg.SetValueEx(k, name, 0, old[1], old[0])
        except FileNotFoundError:
            pass
        except Exception:
            pass


def do_uninstall():
    kill_running()
    _restore_autoplay()
    try:
        set_run_key(False)
    except Exception:
        pass
    import winreg
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINST_KEY)
    except Exception:
        pass
    for p in (os.path.join(start_menu_dir(), APP_NAME + ".lnk"),
              os.path.join(os.path.expanduser("~"), "Desktop", APP_NAME + ".lnk")):
        try:
            if os.path.exists(p):
                os.remove(p)
        except Exception:
            pass
    target = base_dir()
    # 自己删不掉自己：让 cmd 等一下再删整个目录
    subprocess.Popen('cmd.exe /c ping -n 3 127.0.0.1 >nul & rmdir /s /q "%s"' % target,
                     shell=True, creationflags=0x08000000)


class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("%s · 安装" % APP_NAME)
        self.configure(bg=BG)
        self.resizable(False, False)
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        self.s = max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
        self._set_icon()
        self._build()
        self._center()

    def _set_icon(self):
        roots = [getattr(sys, "_MEIPASS", ""), os.path.dirname(os.path.abspath(__file__))]
        for r in roots:
            p = os.path.join(r, "icon.ico")
            if r and os.path.isfile(p):
                try:
                    self.iconbitmap(p)
                    return
                except Exception:
                    pass

    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry("+%d+%d" % ((sw - w) // 2, (sh - h) // 3))

    def _build(self):
        s = self.s
        pad = int(22 * s)
        frm = tk.Frame(self, bg=BG, padx=pad, pady=pad)
        frm.pack(fill="both", expand=True)

        tk.Label(frm, text="安装 %s" % APP_NAME, bg=BG, fg=TEXT,
                 font=(FONT, -int(19 * s), "bold")).pack(anchor="w")
        tk.Label(frm, text="插上 U 盘才出现的桌面体积卡片", bg=BG, fg=MUTED,
                 font=(FONT, -int(10 * s))).pack(anchor="w", pady=(2, int(14 * s)))

        tk.Label(frm, text="安装到", bg=BG, fg=MUTED,
                 font=(FONT, -int(9 * s))).pack(anchor="w")
        tk.Label(frm, text=base_dir(), bg=CARD, fg=TEXT, anchor="w",
                 padx=int(8 * s), pady=int(6 * s),
                 font=(FONT, -int(9 * s))).pack(fill="x", pady=(2, int(14 * s)))

        v1 = tk.BooleanVar(value=True)
        v2 = tk.BooleanVar(value=True)
        v3 = tk.BooleanVar(value=True)
        for var, text in ((v1, "创建桌面快捷方式"), (v2, "开机自启"),
                          (v3, "安装完成后立即运行")):
            tk.Checkbutton(frm, text=text, variable=var, bg=BG, fg=TEXT,
                           selectcolor=CARD, activebackground=BG, activeforeground=TEXT,
                           anchor="w", font=(FONT, -int(10 * s))).pack(fill="x")

        self.status = tk.Label(frm, text="", bg=BG, fg=MUTED,
                               font=(FONT, -int(9 * s)))
        self.status.pack(anchor="w", pady=(int(10 * s), 0))

        btns = tk.Frame(frm, bg=BG)
        btns.pack(fill="x", pady=(int(16 * s), 0))
        tk.Button(btns, text="退出", command=self.destroy, relief="flat", bd=0,
                  bg=CARD, fg=TEXT, activebackground=CARD, activeforeground=TEXT,
                  padx=int(18 * s), pady=int(6 * s),
                  font=(FONT, -int(10 * s))).pack(side="right", padx=(int(8 * s), 0))
        self.btn = tk.Button(btns, text="安装", command=self.install, relief="flat", bd=0,
                             bg=ACCENT, fg="#ffffff", activebackground=ACCENT,
                             activeforeground="#ffffff", padx=int(24 * s),
                             pady=int(6 * s), font=(FONT, -int(10 * s), "bold"))
        self.btn.pack(side="right")

        self.v1, self.v2, self.v3 = v1, v2, v3

    def install(self):
        self.btn.configure(state="disabled")
        self.status.configure(text="正在安装…")
        self.update()
        try:
            do_install(bool(self.v1.get()), bool(self.v2.get()), bool(self.v3.get()))
        except Exception as e:
            self.status.configure(text="安装失败")
            messagebox.showerror(APP_NAME, "安装失败：\n%s" % e)
            self.btn.configure(state="normal")
            return
        self.status.configure(text="安装完成")
        messagebox.showinfo(APP_NAME,
                            "安装完成。\n\n插上 U 盘，桌面右上角就会出现卡片。\n"
                            "没插 U 盘时不会显示，只在托盘留一个图标。")
        self.destroy()


def main():
    if "--uninstall" in sys.argv:
        do_uninstall()
        return
    Installer().mainloop()


if __name__ == "__main__":
    main()
