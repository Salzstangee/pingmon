#!/usr/bin/env python3
# Copyright (c) 2026 Salzstangee - MIT License, see LICENSE
"""PingMon for Windows - a Win9x-style ping monitor on top of pingmon_engine.py.

Targets are kept in ~/.pingmon_targets. tkinter only; the tray icon additionally needs
pystray + pillow (bundled into PingMon.exe) and is simply left out without them.
"""

import ipaddress
import json
import os
import queue
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import urllib.request
import webbrowser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from tkinter import filedialog, messagebox

import pingmon_engine as core

try:
    import pystray
    from PIL import Image
except Exception:       # not installed, or no usable tray backend (pystray raises ValueError)
    pystray = None

APP = "PingMon"
VERSION = "2.1.0"
IS_WINDOWS = sys.platform == "win32"
REPO = "https://github.com/Salzstangee/pingmon"
SELF_UPDATE = IS_WINDOWS and getattr(sys, "frozen", False)    # only the exe can swap itself
SETTINGS_FILE = os.path.expanduser("~/.pingmon_settings.json")
INSTANCE_PORT = 47231   # loopback port that keeps PingMon single-instance
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
DEFAULTS = {"autostart": False, "start_minimized": True, "close_to_tray": False,
            "notify": True, "interval": 1.0, "beep": False, "on_top": False,
            "check_updates": True, "slow_ms": 100, "mini": False, "mini_pos": None,
            "public_ip": False, "auto_public_ip": False}
REFRESH_MS = 250        # UI poll rate
GRAPH_POINTS = 600      # samples kept per host (feeds the graph and the wide loss strip)
GRAPH_WINDOW = 300      # samples the RTT graph spreads across its full width
LOG_LINES = 500         # event log length
DOWN_AFTER = 2          # lost pings in a row before a host is DOWN (beep, toast, red tray icon)
WAN_EVERY = 300         # seconds between automatic public IP checks (off by default: security
                        # software takes unasked calls to such services for malware looking around)
WAN_RETRY = 30          # first retry after a failed check, doubling up to WAN_EVERY
WAN_PLACE_RETRY = 1800  # after a failed ipinfo.io lookup: 1000 a day per public IP, shared by all behind it
WAN_POLL = 5            # seconds between looks at this PC's own address (nothing is sent)

# Win9x system palette
FACE = "#c0c0c0"
SHADOW = "#808080"
HILITE = "#ffffff"
DARK = "#000000"
NAVY = "#000080"
CHECKED = "#e0e0e0"     # face of a switched-on toolbar button (Win9x dithers white into the grey)
# "phosphor" display palette
SCREEN = "#000000"
GREEN = "#00ff00"
DIMGREEN = "#008000"
GRID = "#004000"
RED = "#ff2020"
DIMRED = "#800000"
AMBER = "#ffb000"
YELLOW = "#ffff00"
DIMYELLOW = "#808000"
GREY = "#808080"

# 16x16 pixel art, one char per pixel: . = transparent
PALETTE = {"k": "#000000", "w": "#ffffff", "g": "#00c000", "G": "#00ff00",
           "d": "#008000", "r": "#e00000", "R": "#ff6060", "s": "#808080",
           "l": "#c0c0c0", "n": "#000080", "b": "#0000ff", "y": "#ffff00"}
ICONS = {
    "app": [
        "................",
        ".kkkkkkkkkkkkkk.",
        ".kssssssssssssk.",
        ".kskkkkkkkkkksk.",
        ".kskddddddddksk.",
        ".kskdddddGddksk.",
        ".kskddddGdGdksk.",
        ".kskGGdGddGGksk.",
        ".kskddGddddddsk.",
        ".kskddddddddksk.",
        ".kskkkkkkkkkksk.",
        ".kssssssssssssk.",
        ".kkkkkkkkkkkkkk.",
        ".....kssssk.....",
        "...kkkkkkkkkk...",
        "................"],
    "add": [
        "................",
        "................",
        "......kkkk......",
        "......kGgk......",
        "......kGgk......",
        "......kGgk......",
        "..kkkkkGgkkkkk..",
        "..kGGGGGgGGGGk..",
        "..kgggggggggdk..",
        "..kkkkkGgkkkkk..",
        "......kGgk......",
        "......kGgk......",
        "......kgdk......",
        "......kkkk......",
        "................",
        "................"],
    "sweep": [
        "................",
        ".....kkkkkk.....",
        "...kkddddddkk...",
        "..kddddGddddk...",
        "..kdddGdddddkk..",
        ".kddddGddddddk..",
        ".kdddddGddddddk.",
        ".kddddddGGGGGGk.",
        ".kddddddddddddk.",
        ".kddyddddddddk..",
        "..kddddddddGdk..",
        "..kdddddddddk...",
        "...kkddddddkk...",
        ".....kkkkkk.....",
        "................",
        "................"],
    "remove": [
        "................",
        "................",
        "..kk........kk..",
        ".kRrk......kRrk.",
        "..kRrk....kRrk..",
        "...kRrk..kRrk...",
        "....kRrkkRrk....",
        ".....kRrRrk.....",
        ".....kRrRrk.....",
        "....kRrkkRrk....",
        "...kRrk..kRrk...",
        "..kRrk....kRrk..",
        ".kRrk......kRrk.",
        "..kk........kk..",
        "................",
        "................"],
    "clear": [
        "................",
        "......kkkk......",
        "..kkkkkllkkkkk..",
        "..kwwwwwwwwwsk..",
        "..kkkkkkkkkkkk..",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kwlslslslk...",
        "...kkkkkkkkkk...",
        "................",
        "................"],
    "top": [
        "................",
        ".......kk.......",
        "......kbbk......",
        ".....kbbbbk.....",
        "....kbbbbbbk....",
        "...kkkkbbkkkk...",
        "......kbbk......",
        "......kbbk......",
        "......kbbk......",
        "......kkkk......",
        "................",
        "..kkkkkkkkkkkk..",
        "..knnnnnnnnnnk..",
        "..kkkkkkkkkkkk..",
        "................",
        "................"],
    "lookup": [
        "................",
        "...kkkkk........",
        "..kwwwwwk.......",
        ".kwwbbwwwk......",
        ".kwbwwwwwk......",
        ".kwbwwwwwk......",
        ".kwwwwwwwk......",
        ".kwwwwwwwk......",
        "..kwwwwwk.......",
        "...kkkkkk.......",
        "........kkk.....",
        ".........kkk....",
        "..........kkk...",
        "...........kkk..",
        "............kk..",
        "................"],
    "info": [
        "................",
        ".....kkkkkk.....",
        "...kkwwwwwwkk...",
        "..kwwwwbbwwwwk..",
        "..kwwwwbbwwwwk..",
        ".kwwwwwwwwwwwwk.",
        ".kwwwwbbbwwwwwk.",
        ".kwwwwwbbwwwwwk.",
        ".kwwwwwbbwwwwwk.",
        ".kwwwwwbbwwwwwk.",
        "..kwwwwbbwwwwk..",
        "..kwwwbbbbwwwk..",
        "...kkwwwwwwkk...",
        ".....kkkkkk.....",
        "................",
        "................"],
    "mini": [
        "................",
        "................",
        ".kkkkkkkkkkkkkk.",
        ".knnnnnnnnnnlnk.",
        ".knnnnnnnnnnnnk.",
        ".kkkkkkkkkkkkkk.",
        ".kkkkkkkkkkkkkk.",
        ".kkGkdddddddkkk.",
        ".kkkkkkkkkkkkkk.",
        ".kkGkdddddkkkkk.",
        ".kkkkkkkkkkkkkk.",
        ".kkRkdddddddkkk.",
        ".kkkkkkkkkkkkkk.",
        ".kkkkkkkkkkkkkk.",
        "................",
        "................"],
}


def make_icon(name, zoom=1):
    img = tk.PhotoImage(width=16, height=16)
    for y, row in enumerate(ICONS[name]):
        for x, ch in enumerate(row):
            if ch != ".":
                img.put(PALETTE[ch], (x, y))
    return img.zoom(zoom) if zoom > 1 else img


def pick_font(root, candidates, size, weight="normal"):
    families = {f.lower() for f in tkfont.families(root)}
    for fam in candidates:
        if fam.lower() in families:
            return tkfont.Font(root=root, family=fam, size=size, weight=weight)
    return tkfont.Font(root=root, family=candidates[-1], size=size, weight=weight)


def fmt_dur(secs):
    secs = int(secs)
    if secs < 60:
        return f"{secs}s"
    if secs < 3600:
        return f"{secs // 60}m{secs % 60:02d}s"
    return f"{secs // 3600}h{secs % 3600 // 60:02d}m"


def dns_name(target):
    """What the DNS column shows: the reverse name of an IP, or the address a hostname has."""
    host, _ = core.split_port(target)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        addrs = sorted(core.lookup(host), key=lambda a: a[0] != socket.AF_INET)
        return addrs[0][1] if addrs else "(no DNS)"
    try:
        return socket.gethostbyaddr(host)[0]
    except (OSError, UnicodeError):
        return ""


def label(canvas, x, y, text, anchor, colour, font):
    """Canvas text on a black patch, so grid and graph lines never run through it."""
    item = canvas.create_text(x, y, text=text, anchor=anchor, font=font, fill=colour)
    x0, y0, x1, y1 = canvas.bbox(item)
    canvas.create_rectangle(x0 - 2, y0, x1 + 2, y1, fill=SCREEN, outline="")
    canvas.tag_raise(item)
    return item


def screen_text(app, parent, height=6, follow=False):
    """Black read-only text box with the phosphor colours as tags; shows whole lines only.

    follow: while the box shows its newest line, it keeps showing it when the window resizes.
    """
    wrap = tk.Frame(parent, bd=2, relief="sunken")
    t = tk.Text(wrap, bg=SCREEN, fg=GREEN, font=app.small_mono, bd=0, highlightthickness=0, height=height,
                wrap="word", cursor="arrow", state="disabled", padx=6, pady=4, selectbackground=NAVY,
                selectforeground=AMBER, spacing1=1, spacing2=1)
    sb = tk.Scrollbar(wrap, orient="vertical", command=t.yview)
    t.at_end = True

    def scrolled(first, last):
        t.at_end = float(last) >= 1.0
        sb.set(first, last)

    def resized(event):     # Tk never scrolls past the end: pad so that the top line is never cut
        inner = event.height - 2 * (int(t.cget("bd")) + int(t.cget("highlightthickness"))) - 8
        pady = 4 + (inner % (app.small_mono.metrics("linespace") + 1)) // 2
        if int(t.cget("pady")) != pady:
            t.configure(pady=pady)
        if follow and t.at_end:
            t.see("end")

    t.configure(yscrollcommand=scrolled)
    sb.pack(side="right", fill="y")
    t.pack(side="left", fill="both", expand=True)
    t.indent_px = app.small_mono.measure("0")
    t.tag_configure("head", foreground=AMBER, font=app.mono, spacing1=2, spacing3=2)
    t.bind("<Configure>", resized)
    t.bind("<Control-c>", lambda e: app.root.clipboard_append(t.get("sel.first", "sel.last"))
           if t.tag_ranges("sel") else None)
    return wrap, t


def text_tag(t, colour, indent=0):
    """Tag for a colour whose wrapped lines continue `indent` characters in, under the text."""
    if colour == "head":
        return colour
    name = f"{colour}+{indent}"
    if name not in t.tag_names():
        t.tag_configure(name, foreground=colour, lmargin2=indent * t.indent_px)
    return name


def bevel(canvas, x0, y0, x1, y1, sunken=False):
    """Classic two-tone 3D border, the way Win9x draws a button face."""
    tl, br = (SHADOW, HILITE) if sunken else (HILITE, DARK)
    canvas.create_rectangle(x0, y0, x1, y1, fill=FACE, outline="")
    canvas.create_line(x0, y1 - 1, x0, y0, x1 - 1, y0, fill=tl)
    canvas.create_line(x0, y1 - 1, x1 - 1, y1 - 1, x1 - 1, y0, fill=br)
    if not sunken:
        canvas.create_line(x0 + 1, y1 - 2, x1 - 2, y1 - 2, x1 - 2, y0 + 1, fill=SHADOW)


def load_settings():
    try:
        with open(SETTINGS_FILE) as fh:
            return {**DEFAULTS, **json.load(fh)}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_settings(settings):
    try:
        with open(SETTINGS_FILE, "w") as fh:
            json.dump(settings, fh, indent=2)
    except OSError:
        pass


def launch_parts():
    """(program, arguments) that start PingMon: the exe itself, or pythonw + this script from source."""
    if getattr(sys, "frozen", False):
        return sys.executable, ""
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable, f'"{os.path.abspath(sys.argv[0])}"'


def launch_command():
    """What the Run key starts."""
    exe, args = launch_parts()
    return " ".join(filter(None, (f'"{exe}"', args, "--autostart")))


def autostart_get():
    """Current HKCU Run entry for PingMon, or None (also None off Windows)."""
    if not IS_WINDOWS:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, APP)[0]
    except OSError:
        return None


def autostart_stale(entry):
    """A Run entry that starts a file which is gone: the exe was moved. One that still works, like
    that of an installed copy while another copy runs (a download, a test), is left alone."""
    paths = entry.split('"')[1::2] if entry else []
    return entry != launch_command() and any(not os.path.exists(p) for p in paths)


def autostart_set(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(key, APP)
            except FileNotFoundError:
                pass


def shortcut_path():
    """PingMon.lnk in this user's Start menu (the folder can be redirected, so Windows is asked)."""
    import ctypes
    import uuid
    programs = ctypes.create_string_buffer(uuid.UUID("A77F5D77-2E2B-44C3-A6A2-ABA601054A51").bytes_le, 16)
    shell, ole = ctypes.OleDLL("shell32"), ctypes.WinDLL("ole32")
    found = ctypes.c_void_p()
    try:
        shell.SHGetKnownFolderPath(programs, 0, None, ctypes.byref(found))
        return os.path.join(ctypes.wstring_at(found.value), APP + ".lnk")
    finally:
        ole.CoTaskMemFree(found)


def shortcut_exists():
    try:
        return IS_WINDOWS and os.path.exists(shortcut_path())
    except OSError:
        return False


def shortcut_set(on):
    """Create or delete the Start menu shortcut, with the Windows API and no helper script."""
    path = shortcut_path()
    if not on:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return
    import ctypes
    import uuid

    def guid(text):
        return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)

    def call(obj, slot, *args):     # method number `slot` of a COM object; a failure raises OSError
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kinds = [ctypes.c_wchar_p if isinstance(a, str) else ctypes.c_int if isinstance(a, int)
                 else ctypes.c_void_p for a in args]
        return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(vtable[slot])(obj, *args)

    def release(obj):
        if obj:
            vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtable[2])(obj)

    exe, args = launch_parts()
    ole = ctypes.WinDLL("ole32")
    started = ole.CoInitialize(None) in (0, 1)      # S_OK, or S_FALSE: this thread already had COM
    link, file = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        err = ole.CoCreateInstance(guid("00021401-0000-0000-C000-000000000046"), None, 1,   # ShellLink
                                   guid("000214F9-0000-0000-C000-000000000046"), ctypes.byref(link))
        if err:
            raise ctypes.WinError(err)
        call(link, 20, exe)                         # IShellLinkW::SetPath
        call(link, 11, args)                        # SetArguments
        call(link, 9, os.path.dirname(exe))         # SetWorkingDirectory
        call(link, 7, "Ping monitor for Windows")   # SetDescription
        call(link, 0, guid("0000010B-0000-0000-C000-000000000046"), ctypes.byref(file))     # IPersistFile
        call(file, 6, path, 1)                      # Save
    finally:
        release(file)
        release(link)
        if started:
            ole.CoUninitialize()


def claim_instance():
    """Listen on a loopback port; if another PingMon holds it, ask that one to show itself.

    Returns the listening socket, or None when an existing PingMon answered.
    """
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        srv.bind(("127.0.0.1", INSTANCE_PORT))
        srv.listen(2)
        return srv
    except OSError:
        srv.close()
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=2) as c:
            c.sendall(b"pingmon-show\n")
            if c.recv(16).startswith(b"ok"):
                return None
    except OSError:
        pass
    return False    # port taken by something else: run without the single-instance guard


def version_tuple(tag):
    """'v1.10' -> (1, 10), so 1.10 sorts after 1.9; 1.6.0 equals 1.6; junk sorts lowest."""
    try:
        parts = [int(p) for p in tag.strip().lstrip("vV").split(".")]
    except ValueError:
        return (0,)
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def fetch(url, method="GET", timeout=15):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": f"{APP}/{VERSION}"})
    return urllib.request.urlopen(req, timeout=timeout)


def latest_release():
    """Tag of the newest release, read from where /releases/latest redirects (no API rate limit)."""
    with fetch(f"{REPO}/releases/latest", "HEAD") as resp:
        url = resp.geturl()
    if "/releases/tag/" not in url:
        raise OSError("no release published yet")
    return url.rstrip("/").rsplit("/", 1)[1]


def _retry(action, tries=20):
    """A virus scanner may hold a fresh exe open for a moment: retry briefly before giving up."""
    for i in range(tries):
        try:
            return action()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.25)


def install_update(new_file, exe=sys.executable):
    """Put the downloaded exe in place of the running one, which Windows lets us rename but not
    overwrite: ours steps aside as <exe>.old. No helper cmd script, Defender took that for a trojan."""
    old = exe + ".old"
    try:
        os.remove(old)      # a leftover the last update could not delete
    except FileNotFoundError:
        pass
    _retry(lambda: os.replace(exe, old))
    try:
        _retry(lambda: os.replace(new_file, exe))
    except OSError:
        _retry(lambda: os.replace(old, exe))
        raise


def clean_env():
    """Our environment minus the onefile exe's own PyInstaller state (_PYI_*).

    Inherited, it makes the restarted PingMon.exe (same path) take itself for our child
    and load python312.dll from our temp folder, which is deleted by then.
    """
    mei = getattr(sys, "_MEIPASS", "")
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("_PYI", "_MEIPASS"))
            and not (mei and k.upper() in ("TCL_LIBRARY", "TK_LIBRARY") and v.startswith(mei))}


def drop_old_exe(exe=sys.executable, tries=40):
    """Delete the <exe>.old an update left; it stays locked until the old PingMon has exited."""
    old = exe + ".old"
    for _ in range(tries):
        try:
            os.remove(old)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            time.sleep(0.5)
    return False


def tray_image(alert):
    """The app icon for the tray; the screen turns red while any host is down."""
    pal = dict(PALETTE)
    if alert:
        pal.update(d="#800000", G="#ff4040")
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    for y, row in enumerate(ICONS["app"]):
        for x, ch in enumerate(row):
            if ch != ".":
                h = pal[ch]
                img.putpixel((x, y), (int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16), 255))
    return img.resize((64, 64), Image.NEAREST)


class ToolButton(tk.Label):
    """Flat toolbar button that pops up on hover and sinks on click (IE4 style); a switched-on
    toggle stays pressed on a lighter face, like a checked Win9x toolbar button."""

    def __init__(self, parent, image, text, command):
        super().__init__(parent, image=image, text=text, compound="top",
                         bg=FACE, relief="flat", bd=1, padx=7, pady=2)
        self.command = command
        self.down = False
        self.bind("<Enter>", lambda e: self.down or self.config(relief="raised"))
        self.bind("<Leave>", lambda e: self.config(relief="sunken" if self.down else "flat"))
        self.bind("<ButtonPress-1>", lambda e: self.config(relief="sunken"))
        self.bind("<ButtonRelease-1>", self._release)

    def set_down(self, down):
        self.down = down
        self.config(relief="sunken" if down else "flat", bg=CHECKED if down else FACE)

    def _release(self, event):
        inside = 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self.config(relief="sunken" if self.down else "raised" if inside else "flat")
        if inside:
            self.command()


class SizeGrip(tk.Canvas):
    """The diagonal ribs in the bottom-right corner; dragging them resizes the window."""

    def __init__(self, parent, root, size):
        super().__init__(parent, width=size, height=size, bg=FACE, highlightthickness=0, bd=0,
                         cursor="size_nw_se")
        self.root, self.start = root, None
        for i in range(3):
            o = size - 4 - i * 4
            for d, colour in ((0, HILITE), (1, SHADOW), (2, SHADOW)):
                self.create_line(o + d, size, size, o + d, fill=colour)
        self.bind("<ButtonPress-1>", lambda e: setattr(self, "start", (e.x_root, e.y_root,
                                                                       root.winfo_width(), root.winfo_height())))
        self.bind("<B1-Motion>", self.drag)

    def drag(self, e):
        if self.start and self.root.state() == "normal":
            x, y, w, h = self.start
            self.root.geometry(f"{max(1, w + e.x_root - x)}x{max(1, h + e.y_root - y)}")


class Dialog(tk.Toplevel):
    """Modal grey box with the parent's icon."""

    SEG_W, SEG_GAP, BAR_W = 8, 2, 300

    def __init__(self, parent, title):
        super().__init__(parent, bg=FACE)
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def show(self):
        self.update_idletasks()
        p = self.master
        x = p.winfo_rootx() + (p.winfo_width() - self.winfo_reqwidth()) // 2
        y = p.winfo_rooty() + (p.winfo_height() - self.winfo_reqheight()) // 3
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.deiconify()
        self.grab_set()
        self.focus_set()

    def close(self):
        self.grab_release()
        self.destroy()

    def make_bar(self, parent):
        self.bar = tk.Canvas(parent, width=self.BAR_W, height=18, bg=FACE,
                             highlightthickness=0, bd=2, relief="sunken")
        return self.bar

    def draw_bar(self, frac):
        """Segmented navy progress bar, the Win9x file-copy kind."""
        self.bar.delete("all")
        step = self.SEG_W + self.SEG_GAP
        for i in range(int((self.BAR_W - 2) * frac) // step):
            x = 3 + i * step
            self.bar.create_rectangle(x, 4, x + self.SEG_W - 1, 17, fill=NAVY, outline="")


class SweepDialog(Dialog):
    """Sweeps one or more networks with a segmented Win9x progress bar."""

    def __init__(self, app, networks):
        super().__init__(app.root, "Network Sweep")
        self.app = app
        self.queue = list(networks)
        self.cancel = threading.Event()
        self.state = {"done": 0, "total": 1, "alive": [], "finished": False}
        self.found = []

        body = tk.Frame(self, bg=FACE, padx=12, pady=10)
        body.pack()
        tk.Label(body, image=app.icons["sweep"], bg=FACE).grid(row=0, column=0, rowspan=2,
                                                               sticky="n", padx=(0, 10))
        self.title_lbl = tk.Label(body, text="", bg=FACE, font=app.ui_bold, anchor="w")
        self.title_lbl.grid(row=0, column=1, sticky="w")
        self.info_lbl = tk.Label(body, text="", bg=FACE, font=app.ui_font, anchor="w")
        self.info_lbl.grid(row=1, column=1, sticky="w", pady=(2, 8))
        self.make_bar(body).grid(row=2, column=0, columnspan=2)
        self.btn = tk.Button(body, text="Cancel", width=10, font=app.ui_font,
                             bg=FACE, activebackground=FACE, command=self.on_button)
        self.btn.grid(row=3, column=0, columnspan=2, pady=(12, 0))
        self.bind("<Escape>", lambda e: self.on_button())
        self.show()
        self.next_network()

    def next_network(self):
        if not self.queue or self.cancel.is_set():
            self.finish()
            return
        net = self.queue.pop(0)
        hosts = core.expand(net)
        self.title_lbl.config(text=f"Sweeping {net}")
        self.state = {"done": 0, "total": len(hosts), "alive": [], "finished": False}
        threading.Thread(target=self.run, args=(hosts, self.state), daemon=True).start()
        self.poll()

    def run(self, hosts, st):
        # own loop instead of core.scan(): that one prints to stdout and can't be cancelled
        def probe(h):
            if self.cancel.is_set():
                return h, False
            return h, core.ping(h)[0]

        with ThreadPoolExecutor(max_workers=core.SCAN_WORKERS) as pool:
            for host, ok in pool.map(probe, hosts):
                st["done"] += 1
                if ok:
                    st["alive"].append(host)
        st["finished"] = True

    def poll(self):
        if not self.winfo_exists():
            return
        st = self.state
        self.info_lbl.config(text=f"{st['done']} of {st['total']} addresses probed, "
                                  f"{len(st['alive'])} answering")
        self.draw_bar(st["done"] / max(st["total"], 1))
        if st["finished"]:
            alive = sorted(st["alive"], key=ipaddress.ip_address)
            self.found += [h for h in alive if core.add(h)]
            self.next_network()
        else:
            self.after(100, self.poll)

    def finish(self):
        core.save()
        for h in self.found:
            self.app.log(f"{h:<16} added by sweep", DIMGREEN)
        verb = "Cancelled" if self.cancel.is_set() else "Sweep complete"
        self.title_lbl.config(text=verb)
        self.info_lbl.config(text=f"{len(self.found)} new target(s) added.")
        self.btn.config(text="OK", command=self.close)
        self.bind("<Return>", lambda e: self.close())
        self.bind("<Escape>", lambda e: self.close())
        self.btn.focus_set()

    def on_button(self):
        self.cancel.set()

    def close(self):
        self.cancel.set()
        super().close()


class AboutDialog(Dialog):
    def __init__(self, app):
        super().__init__(app.root, f"About {APP}")
        body = tk.Frame(self, bg=FACE, padx=14, pady=12)
        body.pack()
        tk.Label(body, image=app.big_icon, bg=FACE).grid(row=0, column=0, rowspan=4,
                                                         sticky="n", padx=(0, 14))
        rows = [(f"{APP} for Windows", app.ui_bold),
                (f"Version {VERSION}", app.ui_font),
                ("Interactive ICMP network monitor", app.ui_font),
                ("Copyright (C) 2026 Salzstangee - MIT License", app.ui_font)]
        for i, (text, font) in enumerate(rows):
            tk.Label(body, text=text, bg=FACE, font=font, anchor="w").grid(
                row=i, column=1, sticky="w")
        tk.Frame(body, height=2, bd=1, relief="sunken").grid(
            row=4, column=0, columnspan=2, sticky="we", pady=10)
        tk.Label(body, text=f"Target file:  {core.STATE_FILE}", bg=FACE,
                 font=app.ui_font, anchor="w").grid(row=5, column=0, columnspan=2, sticky="w")
        ok = tk.Button(body, text="OK", width=10, font=app.ui_font, bg=FACE,
                       activebackground=FACE, default="active", command=self.close)
        ok.grid(row=6, column=0, columnspan=2, pady=(12, 0))
        self.bind("<Return>", lambda e: self.close())
        self.bind("<Escape>", lambda e: self.close())
        self.show()


class UpdateDialog(Dialog):
    """Help > Check for Updates: compare with the latest release, download it, swap the exe."""

    def __init__(self, app):
        super().__init__(app.root, "Check for Updates")
        self.app = app
        self.tag = None
        self.cancel = threading.Event()
        self.results = queue.Queue()     # from the worker threads, handled in poll()

        body = tk.Frame(self, bg=FACE, padx=12, pady=10)
        body.pack()
        tk.Label(body, image=app.big_icon, bg=FACE).grid(row=0, column=0, rowspan=2,
                                                         sticky="n", padx=(0, 12))
        self.title_lbl = tk.Label(body, text="Checking for updates...", bg=FACE,
                                  font=app.ui_bold, anchor="w")
        self.title_lbl.grid(row=0, column=1, sticky="w")
        self.info_lbl = tk.Label(body, text=f"Asking GitHub for the latest release.\n"
                                            f"You are running version {VERSION}.",
                                 bg=FACE, justify="left", anchor="w", wraplength=340)
        self.info_lbl.grid(row=1, column=1, sticky="w", pady=(2, 8))
        body.grid_columnconfigure(1, minsize=340)    # fixed width: the box must not jump per step
        self.make_bar(body).grid(row=2, column=0, columnspan=2)
        self.bar.grid_remove()
        self.btns = tk.Frame(body, bg=FACE)
        self.btns.grid(row=3, column=0, columnspan=2, pady=(12, 0))
        self.buttons(("Cancel", self.close))
        self.bind("<Escape>", lambda e: self.close())
        self.show()
        threading.Thread(target=self.check, daemon=True).start()
        self.poll()

    def buttons(self, *specs):
        for w in self.btns.winfo_children():
            w.destroy()
        for i, (text, cmd) in enumerate(specs):
            tk.Button(self.btns, text=text, width=12, bg=FACE, activebackground=FACE,
                      default="active" if i == 0 else "normal", command=cmd).pack(side="left", padx=4)
        self.bind("<Return>", (lambda e: specs[0][1]()) if specs else "")

    def check(self):
        try:
            self.results.put(("latest", latest_release()))
        except Exception as e:
            self.results.put(("error", "Update check failed", f"GitHub could not be reached:\n{e}"))

    def download(self, dest):
        url = f"{REPO}/releases/download/{self.tag}/PingMon.exe"
        try:
            with fetch(url, timeout=30) as resp, open(dest, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while not self.cancel.is_set():
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    self.results.put(("progress", done, total))
            if self.cancel.is_set():
                raise OSError("cancelled")
            with open(dest, "rb") as fh:
                is_exe = fh.read(2) == b"MZ"
            if (total and done != total) or done < 1_000_000 or not is_exe:
                raise OSError(f"incomplete file ({done} bytes)")
        except Exception as e:
            try:
                os.remove(dest)
            except OSError:
                pass
            self.results.put(("error", "Download failed", str(e)))
            return
        self.results.put(("downloaded", dest))

    def poll(self):
        if not self.winfo_exists():
            return
        while not self.results.empty():
            kind, *args = self.results.get_nowait()
            getattr(self, "on_" + kind)(*args)
        self.after(100, self.poll)

    def on_latest(self, tag):
        self.tag = tag
        if version_tuple(tag) <= version_tuple(VERSION):
            self.title_lbl.config(text=f"{APP} is up to date")
            self.info_lbl.config(text=f"Version {VERSION} is the latest release.")
            self.buttons(("OK", self.close))
            return
        self.title_lbl.config(text=f"Version {tag.lstrip('vV')} is available")
        if SELF_UPDATE:
            self.info_lbl.config(text=f"You are running version {VERSION}.\n\n"
                                      f"Update Now downloads it, replaces\n{sys.executable}\n"
                                      "and restarts PingMon. Targets and settings are kept.")
            self.buttons(("Update Now", self.start_download), ("Release Page", self.open_page),
                         ("Later", self.close))
        else:
            self.info_lbl.config(text=f"You are running version {VERSION} from source.\n"
                                      "Get the new files from the release page or git.")
            self.buttons(("Release Page", self.open_page), ("Close", self.close))

    def start_download(self):
        self.title_lbl.config(text=f"Downloading {APP} {self.tag.lstrip('vV')}")
        self.info_lbl.config(text="Connecting...")
        self.bar.grid()
        self.draw_bar(0)
        self.buttons(("Cancel", self.close))
        threading.Thread(target=self.download, args=(sys.executable + ".new",),
                         daemon=True).start()

    def on_progress(self, done, total):
        mb = 1024 * 1024
        self.info_lbl.config(text=f"{done / mb:.1f} of {total / mb:.1f} MB received"
                             if total else f"{done / mb:.1f} MB received")
        self.draw_bar(done / total if total else 0)

    def on_downloaded(self, path):
        try:
            install_update(path)
        except OSError as e:
            self.on_error("Update failed", f"Could not install the new version:\n{e}")
            return
        self.title_lbl.config(text=f"Restarting {APP}...")
        self.info_lbl.config(text="The new version starts in a moment.")
        self.buttons()
        self.after(500, self.app.restart)

    def on_error(self, title, text):
        if self.cancel.is_set():
            return
        self.title_lbl.config(text=title)
        self.info_lbl.config(text=text[:300])
        self.bar.grid_remove()
        self.buttons(("Release Page", self.open_page), ("Close", self.close))

    def open_page(self):
        webbrowser.open(f"{REPO}/releases/tag/{self.tag}" if self.tag else f"{REPO}/releases")
        self.close()

    def close(self):
        self.cancel.set()
        super().close()


def describe_ip(addr):
    ip = ipaddress.ip_address(addr)
    for test, what in ((ip.is_loopback, "loopback"), (ip.is_link_local, "link-local"),
                       (ip.is_multicast, "multicast"), (ip.is_private, "private"),
                       (ip.is_global, "public")):
        if test:
            return f"IPv{ip.version}, {what}"
    return f"IPv{ip.version}"


def ttl_guess(ttl):
    """Replies start at TTL 64 (Linux, macOS, most embedded), 128 (Windows) or 255 (routers)."""
    for start, what in ((64, "Linux/Unix/macOS or embedded"), (128, "Windows"),
                        (255, "router or switch")):
        if ttl <= start:
            hops = start - ttl
            return f"probably {what}, {hops} hop{'' if hops == 1 else 's'} away"
    return ""


HOP_ADDR = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7}")


def next_hop(addr):
    """Gateway that packets to an IPv4 address leave through, or None for a directly
    connected network. Read from the routing table; nothing is sent."""
    if IS_WINDOWS:
        import ctypes

        class Row(ctypes.Structure):    # MIB_IPFORWARDROW
            _fields_ = [(n, ctypes.c_ulong) for n in (
                "dest", "mask", "policy", "next_hop", "if_index", "type", "proto", "age",
                "next_hop_as", "m1", "m2", "m3", "m4", "m5")]
        row = Row()
        dest = struct.unpack("<L", socket.inet_aton(addr))[0]
        err = ctypes.windll.iphlpapi.GetBestRoute(ctypes.c_ulong(dest), ctypes.c_ulong(0),
                                                  ctypes.byref(row))
        if err:
            raise OSError(err, "no route")
        if row.type == 3 or row.next_hop in (0, dest):     # 3 = MIB_IPROUTE_TYPE_DIRECT
            return None
        return socket.inet_ntoa(struct.pack("<L", row.next_hop))
    out = subprocess.run(["ip", "-o", "route", "get", addr], capture_output=True, text=True,
                         timeout=3).stdout
    if not out:
        raise OSError("no route")
    via = re.search(r"\bvia (\S+)", out)
    return via.group(1) if via else None


def local_address(addr):
    """This PC's own address towards addr, or None without a route. Connecting a UDP
    socket sends nothing; it only asks the routing table."""
    try:
        with socket.socket(socket.AF_INET6 if ":" in addr else socket.AF_INET,
                           socket.SOCK_DGRAM) as s:
            s.connect((addr, 9))
            return s.getsockname()[0]
    except OSError:
        return None


def dns_servers():
    """DNS servers this PC asks: GetNetworkParams on Windows (IPv4), resolv.conf elsewhere."""
    if IS_WINDOWS:
        import ctypes

        class AddrString(ctypes.Structure):     # IP_ADDR_STRING, a linked list
            pass
        AddrString._fields_ = [("next", ctypes.POINTER(AddrString)), ("addr", ctypes.c_char * 16),
                               ("mask", ctypes.c_char * 16), ("context", ctypes.c_ulong)]

        class FixedInfo(ctypes.Structure):      # FIXED_INFO
            _fields_ = [("host", ctypes.c_char * 132), ("domain", ctypes.c_char * 132),
                        ("current", ctypes.POINTER(AddrString)), ("dns", AddrString),
                        ("node_type", ctypes.c_uint), ("scope", ctypes.c_char * 260),
                        ("routing", ctypes.c_uint), ("proxy", ctypes.c_uint),
                        ("enable_dns", ctypes.c_uint)]
        size = ctypes.c_ulong(0)
        ctypes.windll.iphlpapi.GetNetworkParams(None, ctypes.byref(size))
        buf = ctypes.create_string_buffer(max(size.value, ctypes.sizeof(FixedInfo)))
        if ctypes.windll.iphlpapi.GetNetworkParams(buf, ctypes.byref(size)):
            return []
        found, node = [], ctypes.cast(buf, ctypes.POINTER(FixedInfo)).contents.dns
        while True:
            found.append(node.addr.decode("ascii", "replace"))
            if not node.next:
                break
            node = node.next.contents
    else:
        try:
            with open("/etc/resolv.conf") as fh:
                found = [w[1] for w in (line.split() for line in fh)
                         if len(w) > 1 and w[0] == "nameserver"]
        except OSError:
            found = []
    servers = []
    for s in found:
        try:
            ip = ipaddress.ip_address(s.split("%")[0])
        except ValueError:
            continue
        if not (ip.is_loopback or ip.is_unspecified) and s not in servers:   # 127.0.0.53 stub
            servers.append(s)
    return servers


PRESETS = {     # Targets > Add Preset: (target, why it is there)
    "Internet": [("1.1.1.1", "Cloudflare"), ("8.8.8.8", "Google"), ("9.9.9.9", "Quad9"),
                 ("google.com", "by name, so DNS is tested too"),
                 ("2606:4700:4700::1111", "Cloudflare over IPv6")],
}


def local_preset():
    """Targets > Add Preset > Local Network: this PC's default gateway and DNS servers."""
    try:
        gw = next_hop("8.8.8.8")    # where traffic to the internet leaves; nothing is sent
    except (OSError, ValueError, subprocess.SubprocessError):
        gw = None
    try:
        dns = dns_servers()
    except (OSError, ValueError, AttributeError):
        dns = []
    gateway = [(gw, "default gateway" + (" and DNS server" if gw in dns else ""))] if gw else []
    return gateway + [(s, "DNS server") for s in dns if s != gw]


IP_ECHO = ("https://api.ipify.org", "https://checkip.amazonaws.com",   # the caller's IPv4 as text,
           "https://ipv4.icanhazip.com")                               # no key and no rate limit


def public_ip():
    """This network's public IPv4 address. The services have no IPv6 address, so it is always IPv4.
    Python on Windows trusts only roots Windows has already fetched; 1.1.1.1's (SSL.com) was not."""
    for url in IP_ECHO:
        try:
            with fetch(url, timeout=8) as resp:
                return str(ipaddress.ip_address(resp.read(64).decode("ascii").strip()))
        except (OSError, ValueError, UnicodeError) as e:
            err = e
    raise err


def ip_place(addr):
    """City, region, country and network (AS) of a public address, from ipinfo.io (no key needed)."""
    with fetch(f"https://ipinfo.io/{addr}/json", timeout=8) as resp:
        info = json.load(resp)
    return {k: str(info.get(k) or "") for k in ("city", "region", "country", "org")}


SCAN_PORTS = {21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS", 80: "HTTP",
              88: "Kerberos", 110: "POP3", 135: "MS RPC", 139: "NetBIOS", 143: "IMAP",
              389: "LDAP", 443: "HTTPS", 445: "SMB", 465: "SMTPS", 554: "RTSP (camera)",
              587: "SMTP submission", 631: "IPP (printer)", 636: "LDAPS", 993: "IMAPS",
              995: "POP3S", 1433: "MS SQL", 1723: "PPTP", 1883: "MQTT", 3306: "MySQL",
              3389: "RDP", 5000: "Synology DSM", 5001: "Synology HTTPS", 5060: "SIP",
              5432: "PostgreSQL", 5900: "VNC", 5985: "WinRM", 8006: "Proxmox", 8080: "HTTP alt",
              8291: "MikroTik Winbox", 8443: "HTTPS alt", 9100: "printer (raw)"}


def probe_port(addr, port, timeout=3.0):
    """TCP connect to one port: ("open", ms, banner), ("closed", ..) on a reset, or
    ("filtered", ..) without any answer. Windows retries a refused connect for about 2s,
    hence the long timeout."""
    with socket.socket(socket.AF_INET6 if ":" in addr else socket.AF_INET,
                       socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        start = time.perf_counter()
        try:
            s.connect((addr, port))
        except ConnectionRefusedError:
            return "closed", None, ""
        except OSError:
            return "filtered", None, ""
        ms = (time.perf_counter() - start) * 1000
        s.settimeout(0.8)       # SSH, FTP, SMTP, ... introduce themselves unasked
        try:
            banner = s.recv(128).decode("ascii", "replace").strip()
        except OSError:
            banner = ""
    banner = "".join(ch for ch in banner.splitlines()[0] if ch.isprintable()) if banner else ""
    return "open", ms, banner[:48]


MTU_NOTES = {9000: "jumbo frames all the way", 1500: "standard Ethernet",
             1492: "PPPoE, typical for DSL", 1420: "WireGuard tunnel"}


def find_mtu(addr, report):
    """Path MTU to an IPv4 address: pings with Don't Fragment set, binary search on the size.
    report(payload, ok) sees every probe. None if the host does not answer at all."""
    def fits(size):
        ok = core.echo(addr, size, True)[0] or core.echo(addr, size, True)[0]   # 1 loss != too big
        report(size, ok)
        return ok

    if not fits(32):
        return None
    if fits(1472):          # 1472 + 28 bytes of IP and ICMP header = 1500
        return 9000 if fits(8972) else 1500
    lo, hi = 32, 1472       # lo gets through, hi doesn't
    while hi - lo > 1:
        mid = (lo + hi) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid)
    return lo + 28


class Console:
    """One phosphor output pane of the Host Info window, written to from a worker thread.

    follow: keep the newest line in view (trace route); otherwise the pane stays at its top.
    """

    COLOURS = {"head": "head", "key": DIMGREEN, "val": GREEN, "warn": AMBER, "bad": RED, "dim": DIMGREEN}

    def __init__(self, parent, app, title, follow=False):
        self.title, self.follow = title, follow
        self.box = tk.LabelFrame(parent, text=f" {title} ", bg=FACE, bd=2, relief="groove")
        wrap, self.text = screen_text(app, self.box, follow=follow)
        wrap.pack(fill="both", expand=True, padx=6, pady=(2, 6))
        self.lines = queue.Queue()      # ("line", segs, key, indent) / ("append", key, text) / ("status", text)
        self.busy = False               # ... and None when the job ends
        self.sections = 0

    def start(self, status, job, *args, clear=True):
        """Run job(*args) in a thread, in a cleared pane unless clear=False (append)."""
        if clear:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            for mark in self.text.mark_names():
                if mark.startswith("line:"):
                    self.text.mark_unset(mark)
            self.text.configure(state="disabled")
            self.sections = 0
        self.busy = True
        self.box.config(text=f" {self.title} - {status} ")
        threading.Thread(target=self.work, args=(job, args), daemon=True).start()

    def work(self, job, args):
        try:
            job(*args)
        except Exception as e:      # a lookup gone wrong must not leave the pane stuck
            self.out(f"error: {e}", "bad")
        self.lines.put(None)

    def drain(self):
        """Move queued output into the pane (UI thread)."""
        wrote = False
        while not self.lines.empty():
            item = self.lines.get_nowait()
            if item is None:
                self.busy = False
                self.box.config(text=f" {self.title} ")
                continue
            if item[0] == "status":
                self.box.config(text=f" {self.title} - {item[1]} ")
                continue
            if not wrote:
                self.text.configure(state="normal")
                wrote = True
            if item[0] == "append":         # e.g. a hop's DNS name that arrived later
                mark = f"line:{item[1]}"
                if mark in self.text.mark_names():
                    self.text.insert(mark, item[2], self.tag("dim", 0))
                continue
            _, segs, key, indent = item
            if self.text.compare("end-1c", "!=", "1.0"):     # no empty line below the last one
                self.text.insert("end", "\n")
            for text, tag in segs:
                self.text.insert("end", text, self.tag(tag, indent))
            if key is not None:
                self.text.mark_set(f"line:{key}", "end-1c")
                self.text.mark_gravity(f"line:{key}", "left")
        if wrote:
            if self.follow:
                self.text.see("end")
            self.text.configure(state="disabled")

    def tag(self, name, indent):
        return text_tag(self.text, self.COLOURS.get(name, GREEN), indent)

    def status(self, text):
        self.lines.put(("status", text))

    def out(self, text, tag="val", key=None, indent=0):
        """One line; where it wraps, it continues `indent` characters in."""
        self.lines.put(("line", [(text, tag)], key, indent))

    def append(self, key, text):
        self.lines.put(("append", key, text))

    def segs(self, *parts, indent=0):
        """One line from (text, tag) parts."""
        self.lines.put(("line", list(parts), None, indent))

    def kv(self, key, value, tag="val"):
        self.segs((f"  {key:<18}", "key"), (value, tag), indent=20)

    def section(self, title):
        if self.sections:
            self.out("")        # blank line between sections, not above the first
        self.sections += 1
        self.out(title, "head")


class HostInfo(tk.Toplevel):
    """Host Info window: where the pings go, DNS, what the monitor saw; a trace route beside it,
    port scan and MTU search on demand."""

    DEAD_HOPS = 3       # the trace gives up after this many silent hops in a row

    def __init__(self, app, target):
        super().__init__(app.root, bg=FACE)
        self.app, self.target = app, target
        self.host, self.port = core.split_port(target)
        self.proc = None
        self.trace_stop = threading.Event()
        self.namer = ThreadPoolExecutor(max_workers=4)     # hop names and a ping, beside the trace
        self.tools_used = False
        self.title(f"Host Info - {target}")
        self.transient(app.root)    # stays above an always-on-top PingMon, hides with it
        self.geometry(f"780x{min(760, self.winfo_screenheight() - 80)}")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())

        head = tk.Frame(self, bg=FACE, padx=10, pady=6)
        head.pack(fill="x")
        tk.Label(head, image=app.icons["lookup"], bg=FACE).pack(side="left", padx=(0, 8))
        tk.Label(head, text=target, bg=FACE, font=app.ui_bold).pack(side="left")
        self.note = tk.Label(head, text="", bg=FACE, fg=SHADOW)
        self.note.pack(side="right")

        btns = tk.Frame(self, bg=FACE, padx=10)
        btns.pack(side="bottom", fill="x", pady=8)
        pane = tk.PanedWindow(self, orient="vertical", bg=FACE, bd=0, sashwidth=6,
                              sashrelief="raised")
        pane.pack(fill="both", expand=True, padx=8)
        self.info = Console(pane, app, "Host Info")
        self.route = Console(pane, app, "Trace Route", follow=True)
        self.tools = Console(pane, app, "Ports & MTU", follow=True)
        pane.add(self.info.box, minsize=120, height=300, stretch="always")
        pane.add(self.route.box, minsize=90, height=190, stretch="always")
        pane.add(self.tools.box, minsize=90, stretch="always")
        self.tools.out("Scan Ports  tries the usual TCP ports: which services answer.", "dim", indent=12)
        self.tools.out("Find MTU    looks for the biggest packet that gets through unfragmented.",
                       "dim", indent=12)
        self.tools.out("On a company PC ask IT before a port scan: security software reports it.",
                       "dim", indent=12)

        def button(text, cmd, side="left"):
            b = tk.Button(btns, text=text, width=12, bg=FACE, activebackground=FACE, command=cmd)
            b.pack(side=side, padx=(0, 6) if side == "left" else (6, 0))
            return b
        self.b_refresh = button("Refresh", self.refresh)
        self.b_trace = button("Trace Route", self.toggle_trace)
        self.b_ports = button("Scan Ports", lambda: self.run_tool("scanning...", self.port_scan))
        self.b_mtu = button("Find MTU", lambda: self.run_tool("searching...", self.mtu))
        button("Close", self.close, "right")
        button("Copy All", self.copy, "right")
        self.update_idletasks()     # never narrower than the button row
        self.minsize(max(480, btns.winfo_reqwidth() + 16), 420)
        self.refresh()
        self.trace()
        self.poll()

    def poll(self):
        if not self.winfo_exists():
            return
        for c in (self.info, self.route, self.tools):
            c.drain()
        self.b_refresh.config(state="disabled" if self.info.busy else "normal")
        self.b_trace.config(text="Stop Trace" if self.route.busy else "Trace Route")
        for b in (self.b_ports, self.b_mtu):
            b.config(state="disabled" if self.tools.busy else "normal")
        self.after(80, self.poll)

    # ---- buttons ---------------------------------------------------------

    def refresh(self):
        if not self.info.busy:
            self.info.start("looking up...", self.general, self.app.host_stats(self.target))

    def toggle_trace(self):
        if self.route.busy:
            self.stop_trace()
        else:
            self.trace()

    def trace(self):
        if not self.route.busy:
            self.trace_stop.clear()
            self.route.start("running...", self.trace_route)

    def run_tool(self, status, job):
        """Port scan and MTU share one pane; results pile up there, the hint goes first."""
        if not self.tools.busy:
            self.tools.start(status, job, clear=not self.tools_used)
            self.tools_used = True

    def stop_trace(self):
        self.trace_stop.set()
        proc = self.proc
        if proc:
            try:
                proc.kill()
            except OSError:
                pass

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append("\n\n".join(c.text.get("1.0", "end-1c")
                                          for c in (self.info, self.route, self.tools)))
        self.note.config(text="Copied to the clipboard.")

    def close(self):
        self.stop_trace()
        self.namer.shutdown(wait=False)
        self.app.info_windows.pop(self.target, None)
        self.destroy()

    # ---- jobs (worker threads) -------------------------------------------

    def general(self, stats):
        c, host, port = self.info, self.host, self.port
        c.section(f"Target  {datetime.now():%H:%M:%S}")
        c.kv("Target", self.target + (f"  (TCP check on port {port})" if port else ""))
        try:
            addrs = [str(ipaddress.ip_address(host))]
            is_name = False
        except ValueError:
            is_name = True
            addrs = sorted(dict.fromkeys(a for _, a in core.lookup(host)), key=lambda a: ":" in a)
            c.kv("Forward lookup", ", ".join(addrs[:4]) if addrs else "failed - name not found",
                 "val" if addrs else "bad")
        if addrs:
            self.where(addrs[0])

        c.section("Reply")
        ok, ms, ttl = core.echo(host)
        if ok:
            c.kv("Echo reply", core.fmt_rtt(ms) + (f", TTL {ttl}: {ttl_guess(ttl)}" if ttl else ""))
        else:
            c.kv("Echo reply", "no reply", "bad")
        if port:
            ok, ms = core.tcp_ping(host, port)
            c.kv(f"TCP port {port}", f"accepts connections ({core.fmt_rtt(ms)})" if ok
                 else "no connection", "val" if ok else "bad")

        c.section("Monitoring")
        if stats:
            self.monitoring(stats)
        else:
            c.out("not in the target list any more", "warn")

        c.section("DNS")      # last: a missing PTR record can take seconds to time out
        if is_name:
            try:
                canon = socket.getaddrinfo(host, None, 0, socket.SOCK_STREAM, 0,
                                           socket.AI_CANONNAME)[0][3]
            except (OSError, UnicodeError, IndexError):
                canon = ""
            if canon and canon.lower() != host.lower():
                c.kv("Canonical name", canon)
        if not addrs:
            c.out("no address to look up", "warn")
            return
        try:
            name, aliases, _ = socket.gethostbyaddr(addrs[0])
        except (OSError, UnicodeError):
            c.kv("Reverse DNS", f"no PTR record for {addrs[0]}", "warn")
            return
        c.kv("Reverse DNS", name + (f"  (aliases: {', '.join(aliases)})" if aliases else ""))
        back = {a for _, a in core.lookup(name)}
        c.kv("Forward check", f"yes, {name} points back" if addrs[0] in back
             else "no, that name resolves elsewhere", "val" if addrs[0] in back else "warn")

    def where(self, addr):
        """Where the pings go: address, next hop, local side. Routing table only, nothing sent."""
        c = self.info
        c.kv("Pings go to", f"{addr}" + (f" port {self.port} (TCP)" if self.port else "")
             + f"  ({describe_ip(addr)})")
        local = local_address(addr)
        if not local:
            c.kv("Route", "none - this PC has no route to that address", "bad")
            return
        if ":" not in addr:
            try:
                gw = next_hop(addr)
            except (OSError, ValueError, subprocess.SubprocessError):
                gw = "?"
            if gw in (None, local, addr):
                c.kv("Next hop", "direct - same network as this PC")
            elif gw != "?":
                c.kv("Next hop", f"{gw}  (gateway)")
        c.kv("Local address", f"{local}  (this PC's side)")

    def monitoring(self, stats):
        c = self.info
        since, state = stats["since"], stats["status"]
        if since:
            state += f" since {since:%H:%M:%S} ({fmt_dur((datetime.now() - since).total_seconds())})"
        c.kv("Status", state, {"DOWN": "bad", "LOST": "warn", "SLOW": "warn"}.get(stats["status"], "val"))
        c.kv("Pings", f"{stats['sent']} sent, {stats['lost']} lost "
                      f"({core.pct(stats['lost'], stats['sent'])})")
        if stats["n"]:
            c.kv("RTT", f"last {core.fmt_rtt(stats['last'])}, min {stats['min']:.1f}, "
                        f"avg {stats['avg']:.1f}, max {stats['max']:.1f} ms")
            if stats["jitter"] is not None:
                c.kv("Jitter", f"{stats['jitter']:.1f} ms (over the last {stats['n']} replies)")
        count, longest, total = stats["outages"]
        c.kv("Outages", f"{count}, longest {fmt_dur(longest)}, total {fmt_dur(total)}"
             if count else "none since PingMon started")

    @staticmethod
    def hop_name(c, key, addr):
        try:
            c.append(key, f"  {socket.gethostbyaddr(addr)[0]}")
        except (OSError, UnicodeError):
            pass

    def answers_ping(self):
        try:
            return any(core.echo(self.host, timeout=2)[0] for _ in range(2))
        except Exception:
            return False

    def trace_route(self):
        c = self.route
        c.out(f"{datetime.now():%H:%M:%S}  route to {self.host}", "head")
        extra = {}
        # -d / -n: hop names are looked up here in parallel, tracert would wait for each one
        if IS_WINDOWS:
            cmd = ["tracert", "-d", "-h", "30", "-w", "1000", self.host]
            extra = {"creationflags": 0x08000000, "encoding": "oem"}
        else:
            tool = shutil.which("traceroute") or shutil.which("tracepath")
            if not tool:
                c.out("neither traceroute nor tracepath is installed", "warn")
                return
            cmd = [tool, "-n", self.host]
        try:
            self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, text=True, errors="replace",
                                         **extra)
        except OSError as e:
            c.out(f"could not start {cmd[0]}: {e}", "bad")
            return
        # routers that never answer a trace are common inside networks; a target that answers
        # pings is reached in the end, so only a trace to a silent host gives up early
        answers = self.namer.submit(self.answers_ping)
        dead, last = 0, None
        for n, line in enumerate(self.proc.stdout):
            line = line.rstrip()
            if not line.strip():
                continue
            hop = re.match(r"\s*(\d+)\??:?\s", line)
            found = HOP_ADDR.findall(line) if hop else []
            # a wrapped hop line continues under the address, after the number and the times
            lead = re.match(r"\s*\d+\??:?\s+(?:(?:<?\d+\s*ms|\*)\s+)*", line) if hop else None
            c.out(line, key=n if found else None, indent=lead.end() if lead else 0)
            if not hop:
                continue
            c.status(f"hop {hop.group(1)}")
            if found or re.search(r"\d\s*ms", line):   # the hop answered, if only "unreachable"
                dead = 0
                if found:
                    last = (hop.group(1), found[-1])
                    self.namer.submit(self.hop_name, c, n, found[-1])
                continue
            dead += 1
            # an offline host would leave 30 hops of timeouts
            if dead >= self.DEAD_HOPS and not answers.result():
                self.proc.kill()
                c.out(f"{dead} hops in a row without any reply and {self.host} does not "
                      f"answer pings - stopped.", "warn")
                c.out(f"The route ends after hop {last[0]} ({last[1]})." if last
                      else "Not even the first hop answered.", "warn")
                break
        self.proc.wait()
        self.proc = None
        if self.trace_stop.is_set():
            c.out("stopped", "warn")

    def address(self, family=None):
        """The target's first address (IPv4 preferred), or None if the name does not resolve."""
        addrs = sorted(core.lookup(self.host), key=lambda a: a[0] != socket.AF_INET)
        return next((a for fam, a in addrs if family in (None, fam)), None)

    def port_scan(self):
        c = self.tools
        c.section(f"Port Scan  {datetime.now():%H:%M:%S}")
        addr = self.address()
        if not addr:
            c.out(f"{self.host} does not resolve - nothing to scan", "bad")
            return
        ports = dict(SCAN_PORTS)
        if self.port:
            ports.setdefault(self.port, "monitored port")
        c.out(f"{len(ports)} common TCP ports on {addr}, all at once", "dim")
        with ThreadPoolExecutor(max_workers=len(ports)) as pool:
            found = list(zip(sorted(ports), pool.map(lambda p: probe_port(addr, p), sorted(ports))))
        states = [state for _, (state, _, _) in found]
        for port, (state, ms, banner) in found:
            if state == "open":
                c.segs((f"{port:>6}/tcp  ", "key"), ("open  ", "val"), (f"{ports[port]:<17}", "val"),
                       (core.fmt_rtt(ms).rjust(7), "dim"), (f"  {banner}" if banner else "", "dim"), indent=12)
        opened, closed = states.count("open"), states.count("closed")
        if not opened:
            c.out("no open port among these", "warn")
        c.out(f"{opened} open, {closed} closed (the host refuses), "
              f"{states.count('filtered')} without answer (firewall or offline)",
              "val" if opened or closed else "warn")

    def mtu(self):
        c = self.tools
        c.section(f"MTU  {datetime.now():%H:%M:%S}")
        addr = self.address(socket.AF_INET)
        if not addr:
            c.out("the MTU search works over IPv4 only, and this host has no IPv4 address"
                  if self.address() else f"{self.host} does not resolve", "warn")
            return
        c.out(f"pings to {addr} with Don't Fragment set, payload + 28 bytes IP/ICMP header", "dim")

        def report(size, ok):
            c.segs((f"{size:>6} + 28 = {size + 28:<5}", "key"),
                   ("  fits" if ok else "  too big or no reply", "val" if ok else "warn"))
        mtu = find_mtu(addr, report)
        if mtu is None:
            c.out("no echo reply at all - the MTU search needs a host that answers ping", "bad")
            return
        note = MTU_NOTES.get(mtu) or ("1500 is not getting through: a VPN, tunnel or PPPoE "
                                      "on the way adds its own header" if mtu < 1500 else "")
        c.kv("Path MTU", f"{mtu} bytes" + (f"  ({note})" if note else ""), "val")
        c.kv("TCP MSS", f"{mtu - 40} bytes (MTU minus 40 bytes IP/TCP header)")


def desktop_area(root):
    """(x, y, width, height) of all monitors together; Tk only knows the primary one."""
    if IS_WINDOWS:
        try:
            import ctypes
            m = ctypes.windll.user32.GetSystemMetrics
            return m(76), m(77), m(78), m(79)       # SM_X/Y/CX/CYVIRTUALSCREEN
        except (OSError, AttributeError):
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


class MiniBar(tk.Toplevel):
    """Mini mode: a small borderless always-on-top list in place of the main window.
    Drag it anywhere; double-click a host or the caption button for the full window."""

    STRIP = 12          # pings shown per host

    def __init__(self, app):
        super().__init__(app.root, bg=FACE, bd=2, relief="raised")
        self.app = app
        self.size = None
        self.drag = None
        self.drawn = None       # what the list showed when last drawn
        self.overrideredirect(True)
        self.attributes("-topmost", True)

        self.cap = tk.Frame(self, bg=NAVY)
        self.cap.pack(fill="x")
        self.caption = tk.Label(self.cap, text=APP, bg=NAVY, fg="white", font=app.ui_bold,
                                anchor="w", padx=3)
        self.caption.pack(side="left", fill="x", expand=True)
        btn = tk.Canvas(self.cap, width=16, height=14, highlightthickness=0, bg=FACE)
        btn.pack(side="right", padx=2, pady=2)
        bevel(btn, 0, 0, 16, 14)
        for x0, y0 in ((6, 2), (3, 5)):        # Win9x "restore" glyph: two stacked windows
            btn.create_rectangle(x0, y0, x0 + 6, y0 + 5, fill=FACE, outline=DARK)
            btn.create_line(x0, y0 + 1, x0 + 7, y0 + 1, fill=DARK)
        btn.bind("<ButtonRelease-1>", lambda e: app.show_window())

        self.canvas = tk.Canvas(self, bg=SCREEN, highlightthickness=0, bd=0)
        self.canvas.pack(padx=1, pady=1)
        for w in (self.cap, self.caption, self.canvas):
            w.bind("<ButtonPress-1>", self.grab)
            w.bind("<B1-Motion>", self.move)
            w.bind("<ButtonRelease-1>", lambda e: app.persist())
            w.bind("<Button-3>", self.context)
        self.caption.bind("<Double-Button-1>", lambda e: app.show_window())
        self.canvas.bind("<Double-Button-1>", self.open_host)
        self.menu = tk.Menu(self)
        self.menu.add_command(label=f"Restore {APP}", command=app.show_window)
        self.menu.add_separator()
        self.menu.add_command(label="Exit", command=app.quit)

        self.rows = []
        self.draw(getattr(app, "items", []))
        self.update_idletasks()
        x0, y0, dw, dh = desktop_area(app.root)
        pos = app.settings.get("mini_pos")
        if not (pos and x0 <= pos[0] < x0 + dw - 40 and y0 <= pos[1] < y0 + dh - 20):
            pos = (app.root.winfo_screenwidth() - self.winfo_reqwidth() - 24, 80)  # top right
        self.geometry(f"+{pos[0]}+{pos[1]}")

    def grab(self, event):
        self.drag = (event.x_root - self.winfo_x(), event.y_root - self.winfo_y())

    def move(self, event):
        if self.drag:
            x, y = event.x_root - self.drag[0], event.y_root - self.drag[1]
            self.geometry(f"+{x}+{y}")
            self.app.settings["mini_pos"] = [x, y]

    def context(self, event):
        self.menu.tk_popup(event.x_root, event.y_root)

    def open_host(self, event):
        i = int(event.y // self.row_h)
        if 0 <= i < len(self.rows):
            self.app.selected = self.rows[i]
        self.app.show_window()

    def draw(self, items):
        app, c = self.app, self.canvas
        key = (tuple((h, t["checked"]) for h, t in items), app.slow_ms.get())
        if key == self.drawn:
            return
        self.drawn = key
        f = app.small_mono
        cw, self.row_h = f.measure("0"), f.metrics("linespace") + 3
        self.rows = [h for h, _ in items]
        hostw = max([len(h) for h in self.rows] + [12])     # the whole name, however long
        x_host, x_rtt = 16, 16 + (hostw + 9) * cw      # RTT is right-aligned at x_rtt
        width = x_rtt + 8 + self.STRIP * 4 + 4
        height = max(len(items), 1) * self.row_h + 2
        if (width, height) != self.size:
            self.size = (width, height)
            c.config(width=width, height=height)
        c.delete("all")
        for i, (host, t) in enumerate(items):
            top = i * self.row_h + 1
            mid = top + self.row_h // 2
            status, fg = app.status_of(host, t)
            c.create_oval(5, mid - 4, 13, mid + 4, fill=fg, outline=DARK)
            c.create_text(x_host, mid, text=host, anchor="w", font=f, fill=fg)
            c.create_text(x_rtt, mid, text=t["rtt"] if t["up"] else status, anchor="e", font=f,
                          fill=fg)
            seen = [up for up, _ in app.samples.get(host, ())][-self.STRIP:]
            x = x_rtt + 8 + (self.STRIP - len(seen)) * 4
            for ok in seen:
                c.create_rectangle(x, top + 3, x + 2, top + self.row_h - 3,
                                   fill=DIMGREEN if ok else RED, outline="")
                x += 4
        if not items:
            c.create_text(6, self.row_h // 2 + 1, text="no targets", anchor="w", font=f,
                          fill=DIMGREEN)
        down = sum(1 for h, _ in items if app.alarm.get(h))     # counted as in the main title
        up = sum(1 for h, t in items if t["up"] is not None and not app.alarm.get(h))
        bg = DIMRED if down else NAVY       # the caption turns red while a host is down
        self.cap.config(bg=bg)
        self.caption.config(bg=bg, text=f"{APP}  {up}/{len(items)} up"
                                        + (f"  {down} DOWN" if down else ""))


class App:
    def __init__(self, root, server=None):
        self.root = root
        self.settings = load_settings()
        self.events = queue.Queue()     # tray and second-instance requests, handled in tick()
        self.tray = None
        self.tray_state = None
        self.told_tray = False
        self.selected = None
        self.samples = {}           # host -> deque of (up, rtt_ms)
        self.last_checked = {}      # host -> datetime of the last sample taken
        self.alarm = {}             # host -> True while DOWN, False once seen up
        self.since = {}             # host -> start of the current UP/DOWN period
        self.outages = {}           # host -> [count, longest_s, total_s]
        self.counts = {}            # host -> samples taken in total, scrolls the graph grid
        self.names = {}             # host -> DNS column text
        self.resolving = set()
        self.resolver = ThreadPoolExecutor(max_workers=8)
        self.info_windows = {}      # host -> open HostInfo window
        self.rows = []              # host order as drawn
        self.items = []             # (host, target) snapshot of the last tick
        self.list_key = self.graph_key = None   # what list and graph showed when last drawn
        self.mini = None            # MiniBar while in mini mode
        self.wan = None             # (public IP, place) of the last check that got an answer
        self.wan_ok = False         # the status bar shows that address, not "no answer"
        self.wan_kick = threading.Event()   # check the public IP now

        root.title(f"{APP} - Network Monitor")
        root.configure(bg=FACE)
        root.geometry("900x620")
        root.minsize(640, 420)
        root.option_add("*Menu.tearOff", 0)

        self.ui_font = pick_font(root, ["MS Sans Serif", "Microsoft Sans Serif",
                                        "Tahoma", "DejaVu Sans"], 8)
        self.ui_bold = pick_font(root, ["MS Sans Serif", "Microsoft Sans Serif",
                                        "Tahoma", "DejaVu Sans"], 8, "bold")
        self.mono = pick_font(root, ["Fixedsys", "Terminal", "Lucida Console",
                                     "Courier New", "DejaVu Sans Mono"], 10)
        self.small_mono = pick_font(root, ["Lucida Console", "Courier New", "DejaVu Sans Mono"], 9)
        root.option_add("*Font", self.ui_font)
        self.header_h = self.ui_font.metrics("linespace") + 6

        # pixel art only scales cleanly by whole numbers: 16 px up to 125 %, 32 px from 150 %
        zoom = max(1, int(root.winfo_fpixels("1i") / 96 + 0.5))
        self.icons = {n: make_icon(n, zoom) for n in ICONS}
        self.big_icon = make_icon("app", 2 * zoom)
        root.iconphoto(True, make_icon("app", 2), make_icon("app"))
        self.grip = 12 * zoom

        st = self.settings
        core.INTERVAL = float(st["interval"])
        if IS_WINDOWS:   # the registry is the truth: Task Manager can remove the entry too
            st["autostart"] = autostart_get() is not None
        self.interval = tk.DoubleVar(value=core.INTERVAL)
        self.on_top = tk.BooleanVar(value=st["on_top"])
        self.beep = tk.BooleanVar(value=st["beep"])
        self.v_autostart = tk.BooleanVar(value=st["autostart"])
        self.v_shortcut = tk.BooleanVar(value=shortcut_exists())
        self.v_minimized = tk.BooleanVar(value=st["start_minimized"])
        self.v_close_tray = tk.BooleanVar(value=st["close_to_tray"])
        self.v_notify = tk.BooleanVar(value=st["notify"])
        self.v_updates = tk.BooleanVar(value=st["check_updates"])
        self.slow_ms = tk.IntVar(value=st["slow_ms"])
        self.v_wan = tk.BooleanVar(value=st["public_ip"])
        self.v_wan_auto = tk.BooleanVar(value=st["auto_public_ip"])
        self.wan_on, self.wan_auto = st["public_ip"], st["auto_public_ip"]  # the same, for the lookup thread
        root.attributes("-topmost", self.on_top.get())

        self.build_menu()
        self.build_toolbar()
        self.build_statusbar()
        self.build_body()
        self.bind_keys()
        root.update_idletasks()     # never so narrow that the toolbar or its Add button are cut off
        root.minsize(max(640, self.toolbar.winfo_reqwidth() + 12), 420)

        core.load()
        threading.Thread(target=core.worker, daemon=True).start()
        threading.Thread(target=self.watch_wan, daemon=True).start()
        self.log(f"{APP} {VERSION} started, {len(core.targets)} target(s) loaded", AMBER)
        self.server = server
        if server:
            threading.Thread(target=self.listen, daemon=True).start()
        self.start_tray()
        if st["autostart"] and autostart_stale(autostart_get()):
            autostart_set(True)     # exe was moved: point the Run entry at the new path
            self.log("autostart entry updated to this program's location", AMBER)
        if "\\winget\\packages\\" in sys.executable.lower() and not self.v_shortcut.get():
            self.log("tip: Settings > Add to Start Menu lets Windows search find PingMon", AMBER)
        if st["mini"]:      # quit in mini mode last time
            self.enter_mini()
        elif "--autostart" in sys.argv and st["start_minimized"] and self.tray:
            root.withdraw()
        if "--updated" in sys.argv:
            self.log(f"updated to version {VERSION}", AMBER)
        if SELF_UPDATE:
            threading.Thread(target=drop_old_exe, daemon=True).start()
        if st["check_updates"]:
            threading.Thread(target=self.quiet_update_check, daemon=True).start()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.tick()

    # ---- layout --------------------------------------------------------

    def build_menu(self):
        m = tk.Menu(self.root)
        f = tk.Menu(m)
        f.add_command(label="Import Targets...", underline=0, command=self.import_targets)
        f.add_command(label="Export Targets...", underline=0, command=self.export_targets)
        f.add_separator()
        f.add_command(label="Exit", underline=1, accelerator="Alt+F4", command=self.quit)
        m.add_cascade(label="File", underline=0, menu=f)

        t = tk.Menu(m)
        t.add_command(label="Add Target", underline=0, accelerator="Ctrl+N",
                      command=self.focus_entry)
        pr = tk.Menu(t)
        pr.add_command(label="Internet (Cloudflare, Google, Quad9)", underline=0,
                       command=lambda: self.add_preset("Internet"))
        pr.add_command(label="Local Network (Gateway, DNS)", underline=0,
                       command=lambda: self.add_preset("Local Network"))
        t.add_cascade(label="Add Preset", underline=4, menu=pr)
        t.add_command(label="Sweep Network...", underline=0, accelerator="Ctrl+S",
                      command=self.ask_sweep)
        t.add_separator()
        t.add_command(label="Host Info...", underline=0, accelerator="Alt+Enter",
                      command=self.host_info)
        t.add_command(label="Remove Selected", underline=0, accelerator="Del",
                      command=self.remove_selected)
        t.add_command(label="Copy Address", underline=0, accelerator="Ctrl+C",
                      command=self.copy_selected)
        t.add_separator()
        t.add_command(label="Clear (keep #1)", underline=1, command=lambda: self.clear(True))
        t.add_command(label="Clear All", underline=6, command=lambda: self.clear(False))
        m.add_cascade(label="Targets", underline=0, menu=t)

        v = tk.Menu(m)
        iv = tk.Menu(v)
        for sec in (1, 2, 5, 10, 30):
            iv.add_radiobutton(label=f"{sec} second{'s' if sec > 1 else ''}",
                               variable=self.interval, value=float(sec),
                               command=self.set_interval)
        v.add_cascade(label="Ping Interval", underline=0, menu=iv)
        sl = tk.Menu(v)
        for ms in (0, 20, 50, 100, 200, 500):
            sl.add_radiobutton(label=f"{ms} ms" if ms else "Off", variable=self.slow_ms,
                               value=ms, command=self.set_slow)
        v.add_cascade(label="Slow Threshold (yellow)", underline=0, menu=sl)
        v.add_separator()
        v.add_command(label="Mini Mode", underline=0, accelerator="Ctrl+M",
                      command=self.enter_mini)
        v.add_checkbutton(label="Always on Top", underline=0, variable=self.on_top,
                          command=self.apply_top)
        v.add_checkbutton(label="Beep on Host Down", underline=0, variable=self.beep,
                          command=self.persist)
        v.add_checkbutton(label="Show Public IP", underline=12, variable=self.v_wan,
                          command=self.toggle_wan)
        v.add_checkbutton(label="Check Public IP Automatically (asks ipify.org, ipinfo.io)", underline=0,
                          variable=self.v_wan_auto, command=self.toggle_wan_auto)
        v.add_separator()
        v.add_command(label="Clear Event Log", underline=6, command=self.clear_log)
        m.add_cascade(label="View", underline=0, menu=v)

        st = tk.Menu(m, postcommand=lambda: self.v_shortcut.set(shortcut_exists()))    # deleted by hand?
        tray = "normal" if pystray else "disabled"
        st.add_checkbutton(label="Add to Start Menu", underline=0, variable=self.v_shortcut,
                           command=self.toggle_shortcut,
                           state="normal" if IS_WINDOWS else "disabled")
        st.add_checkbutton(label="Start with Windows", underline=0, variable=self.v_autostart,
                           command=self.toggle_autostart,
                           state="normal" if IS_WINDOWS else "disabled")
        st.add_checkbutton(label="Start Minimized to Tray", underline=6,
                           variable=self.v_minimized, command=self.persist, state=tray)
        st.add_separator()
        st.add_checkbutton(label="Close to Tray (keep running)", underline=0,
                           variable=self.v_close_tray, command=self.persist, state=tray)
        st.add_checkbutton(label="Tray Notification on Host Down", underline=0,
                           variable=self.v_notify, command=self.persist, state=tray)
        st.add_separator()
        st.add_checkbutton(label="Check for Updates on Startup", underline=10,
                           variable=self.v_updates, command=self.persist)
        if not pystray:
            st.add_separator()
            st.add_command(label="(tray needs: pip install pystray pillow)", state="disabled")
        m.add_cascade(label="Settings", underline=0, menu=st)

        h = tk.Menu(m)
        h.add_command(label="Check for Updates...", underline=0, command=lambda: UpdateDialog(self))
        h.add_separator()
        h.add_command(label=f"About {APP}...", underline=0, command=lambda: AboutDialog(self))
        m.add_cascade(label="Help", underline=0, menu=h)
        self.root.config(menu=m)

        self.ctx = tk.Menu(self.root)
        self.ctx.add_command(label="Host Info...", command=self.host_info)
        self.ctx.add_separator()
        self.ctx.add_command(label="Copy Address", command=self.copy_selected)
        self.ctx.add_command(label="Remove", command=self.remove_selected)

        self.wan_menu = tk.Menu(self.root)     # filled in wan_popup

    def build_toolbar(self):
        bar = tk.Frame(self.root, bg=FACE, bd=1, relief="raised")
        bar.pack(fill="x")
        inner = tk.Frame(bar, bg=FACE)
        inner.pack(fill="x", padx=2, pady=2)

        tk.Frame(inner, width=3, bd=1, relief="raised", bg=FACE).pack(
            side="left", fill="y", padx=(0, 4))   # Win9x toolbar grip
        for icon, text, cmd in (("add", "Add", self.add_from_entry),
                                ("sweep", "Sweep", self.ask_sweep),
                                ("remove", "Remove", self.remove_selected),
                                ("clear", "Clear", lambda: self.clear(True))):
            ToolButton(inner, self.icons[icon], text, cmd).pack(side="left")
        tk.Frame(inner, width=2, bd=1, relief="sunken").pack(side="left", fill="y", padx=6)
        ToolButton(inner, self.icons["lookup"], "Info", self.host_info).pack(side="left")
        ToolButton(inner, self.icons["mini"], "Mini", self.enter_mini).pack(side="left")
        self.top_button = ToolButton(inner, self.icons["top"], "On Top", self.toggle_top)
        self.top_button.pack(side="left")
        self.top_button.set_down(self.on_top.get())
        ToolButton(inner, self.icons["info"], "About",
                   lambda: AboutDialog(self)).pack(side="left")
        tk.Frame(inner, width=2, bd=1, relief="sunken").pack(side="left", fill="y", padx=6)

        tk.Label(inner, text="Target:", bg=FACE, underline=0).pack(side="left")
        # Add first from the right, then the box takes what is left: neither is ever cut off
        tk.Button(inner, text="Add", width=7, bg=FACE, activebackground=FACE,
                  command=self.add_from_entry).pack(side="right", padx=(0, 4))
        self.entry = tk.Entry(inner, width=12, relief="sunken", bd=2, bg="white",
                              highlightthickness=0, font=self.mono)
        self.entry.pack(side="left", fill="x", expand=True, padx=(4, 4), ipady=1)
        self.entry.bind("<Return>", lambda e: self.add_from_entry())
        self.toolbar = inner

    def build_body(self):
        pane = tk.PanedWindow(self.root, orient="vertical", bg=FACE, bd=0,
                              sashwidth=6, sashrelief="raised")
        pane.pack(fill="both", expand=True, padx=4, pady=(4, 2))

        # target list
        # header on its own canvas above the rows, with a bevelled corner over the scrollbar,
        # like WlanMon's tables; it follows the rows when they scroll sideways
        top = tk.Frame(pane, bg=FACE, bd=2, relief="sunken")
        self.list_head = tk.Canvas(top, bg=FACE, height=self.header_h, highlightthickness=0, bd=0)
        corner = tk.Canvas(top, bg=FACE, height=self.header_h, width=1, highlightthickness=0, bd=0)
        corner.bind("<Configure>", lambda e: (corner.delete("all"), bevel(corner, 0, 0, e.width, e.height)))
        self.list = tk.Canvas(top, bg=SCREEN, highlightthickness=0, bd=0)
        sb = tk.Scrollbar(top, orient="vertical", command=self.list_yview)
        self.list_hsb = tk.Scrollbar(top, orient="horizontal", command=self.list.xview)
        self.list.configure(yscrollcommand=sb.set, xscrollcommand=lambda first, last: (
            self.list_hsb.set(first, last), self.list_head.xview_moveto(first)))
        self.list_head.grid(row=0, column=0, sticky="ew")
        corner.grid(row=0, column=1, sticky="nsew")
        self.list.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")
        self.list_hsb.grid(row=2, column=0, sticky="ew")
        self.list_hsb.grid_remove()     # only while the columns are wider than the window
        top.grid_rowconfigure(1, weight=1)
        top.grid_columnconfigure(0, weight=1)
        self.list.bind("<Button-1>", self.on_click)
        self.list.bind("<Button-3>", self.on_context)
        self.list.bind("<Double-Button-1>", lambda e: self.row_at(e.y) and self.host_info())
        self.list.bind("<MouseWheel>",
                       lambda e: self.list_yview("scroll", -e.delta // 120, "units"))
        self.list.bind("<Shift-MouseWheel>", lambda e: self.list.xview("scroll", -e.delta // 40, "units"))
        self.list.bind("<Button-4>", lambda e: self.list_yview("scroll", -1, "units"))
        self.list.bind("<Button-5>", lambda e: self.list_yview("scroll", 1, "units"))
        pane.add(top, minsize=120, stretch="always")

        # graph + event log side by side, each in a classic group box, always half and half
        bottom = tk.Frame(pane, bg=FACE)
        bottom.grid_rowconfigure(0, weight=1)
        bottom.grid_columnconfigure((0, 1), weight=1, uniform="half")
        gbox = tk.LabelFrame(bottom, text=" RTT History ", bg=FACE, bd=2, relief="groove")
        gbox.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        gwrap = tk.Frame(gbox, bd=2, relief="sunken")
        gwrap.pack(fill="both", expand=True, padx=6, pady=(2, 6))
        self.graph = tk.Canvas(gwrap, bg=SCREEN, highlightthickness=0, height=150, width=200)
        self.graph.pack(fill="both", expand=True)
        self.graph_box = gbox

        lbox = tk.LabelFrame(bottom, text=" Event Log ", bg=FACE, bd=2, relief="groove")
        lbox.grid(row=0, column=1, sticky="nsew", padx=(3, 0))
        lwrap, self.logbox = screen_text(self, lbox, height=8, follow=True)
        lwrap.pack(fill="both", expand=True, padx=6, pady=(2, 6))
        self.logbox.configure(width=40)
        pane.add(bottom, minsize=110, height=200, stretch="always")

    WAN_IDLE = ["Public IP: click to check", "click to check", "Public IP"]     # longest first, see fit_wan
    WAN_CHECKING = ["Public IP: checking...", "checking..."]
    STATUS_WIDTHS = {"clock": 8, "interval": 10, "loss": 18, "down": 7, "up": 6, "targets": 9}

    def build_statusbar(self):
        bar = tk.Frame(self.root, bg=FACE)
        bar.pack(side="bottom", fill="x", padx=(2, 0), pady=(2, 0))
        SizeGrip(bar, self.root, self.grip).pack(side="right", anchor="se")
        self.status = {}
        self.wan_texts = self.WAN_CHECKING if self.wan_auto else self.WAN_IDLE
        # packed from the right, so in a narrow window the message on the left gives way first
        for key in ("clock", "interval", "loss", "down", "up", "targets", "wan", "msg"):
            lbl = tk.Label(bar, text="", bg=FACE, bd=1, relief="sunken", anchor="w",
                           padx=4, pady=1, width=self.STATUS_WIDTHS.get(key))
            if key == "msg":
                lbl.pack(side="left", fill="x", expand=True, padx=(0, 2), pady=(0, 2))
            else:
                lbl.pack(side="right", padx=(0, 2), pady=(0, 2))
            self.status[key] = lbl
        wan = self.status["wan"]
        for button in ("<Button-1>", "<Button-3>"):
            wan.bind(button, self.wan_popup)
        if not self.wan_on:
            wan.pack_forget()

    def bind_keys(self):
        r = self.root
        r.bind("<Delete>", lambda e: None if e.widget is self.entry else self.remove_selected())
        r.bind("<Control-n>", lambda e: self.focus_entry())
        r.bind("<Control-s>", lambda e: self.ask_sweep())
        r.bind("<Control-m>", lambda e: self.enter_mini())
        r.bind("<Control-c>", lambda e: None if e.widget is self.entry else self.copy_selected())
        r.bind("<Up>", lambda e: self.move_sel(-1))
        r.bind("<Down>", lambda e: self.move_sel(1))
        r.bind("<Alt-Return>", lambda e: self.host_info())

    # ---- actions --------------------------------------------------------

    def focus_entry(self):
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    def add_from_entry(self):
        tokens = self.entry.get().split()
        if not tokens:
            self.focus_entry()
            self.flash("Type an address into the Target box first.")
            return
        self.entry.delete(0, "end")
        nets = []
        for tok in tokens:
            hosts = core.expand(tok)
            if hosts is None:
                if core.add(tok):
                    self.log(f"{tok:<16} added", DIMGREEN)
                else:
                    self.flash(f"{tok} is already listed.")
            elif len(hosts) > core.MAX_SCAN_HOSTS:
                messagebox.showerror(APP, f"{tok} covers {len(hosts)} addresses.\n\n"
                                          f"The limit is {core.MAX_SCAN_HOSTS}.", parent=self.root)
            else:
                nets.append(tok)
        core.save()
        if nets:
            SweepDialog(self, nets)

    def add_preset(self, name):
        entries = local_preset() if name == "Local Network" else PRESETS[name]
        if not entries:
            self.flash("Found neither a default gateway nor a DNS server.")
            return
        added = 0
        for host, why in entries:
            if ":" in host and not local_address(host):    # a target that could only be DOWN
                self.log(f"{host} left out - this PC has no IPv6 route", GREY)
            elif core.add(host):
                added += 1
                self.log(f"{host:<16} added - {why}", DIMGREEN)
        core.save()
        self.flash(f"{name} preset: {added} target(s) added"
                   + (f", {len(entries) - added} skipped or already listed." if added < len(entries)
                      else "."))

    def ask_sweep(self):
        d = Dialog(self.root, "Sweep Network")
        body = tk.Frame(d, bg=FACE, padx=12, pady=10)
        body.pack()
        tk.Label(body, image=self.icons["sweep"], bg=FACE).grid(row=0, column=0, rowspan=2,
                                                                sticky="n", padx=(0, 10))
        tk.Label(body, text="Network to sweep (CIDR, max /22):", bg=FACE).grid(
            row=0, column=1, sticky="w")
        e = tk.Entry(body, width=26, bd=2, relief="sunken", font=self.mono,
                     highlightthickness=0)
        e.grid(row=1, column=1, sticky="w", pady=(4, 2))
        tk.Label(body, text="Only addresses that answer are added. On a company\n"
                            "network ask IT first: a sweep looks like an attack.", bg=FACE,
                 fg=SHADOW, justify="left").grid(row=2, column=1, sticky="w")
        btns = tk.Frame(body, bg=FACE)
        btns.grid(row=3, column=0, columnspan=2, pady=(12, 0))

        def go(_=None):
            net = e.get().strip()
            hosts = core.expand(net)
            if hosts is None:
                messagebox.showerror(APP, f"'{net}' is not a network.\n\n"
                                          "Example: 10.20.30.0/24", parent=d)
                return
            if len(hosts) > core.MAX_SCAN_HOSTS:
                messagebox.showerror(APP, f"{net} covers {len(hosts)} addresses.\n\n"
                                          f"The limit is {core.MAX_SCAN_HOSTS}.", parent=d)
                return
            d.close()
            SweepDialog(self, [net])

        tk.Button(btns, text="OK", width=10, bg=FACE, activebackground=FACE,
                  default="active", command=go).pack(side="left", padx=4)
        tk.Button(btns, text="Cancel", width=10, bg=FACE, activebackground=FACE,
                  command=d.close).pack(side="left", padx=4)
        d.bind("<Return>", go)
        d.bind("<Escape>", lambda _: d.close())
        d.show()
        e.focus_set()

    def remove_selected(self):
        host = self.selected
        if host and core.remove(host):
            core.save()
            self.log(f"{host:<16} removed", GREY)
            idx = self.rows.index(host) if host in self.rows else 0
            with core.lock:
                left = list(core.targets)
            self.selected = left[min(idx, len(left) - 1)] if left else None

    def copy_wan(self):
        if self.wan_ok:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.wan[0])
            self.flash(f"Copied {self.wan[0]} to the clipboard.")
        else:
            self.flash("Public IP not known right now.")

    def copy_selected(self):
        if self.selected:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.selected)
            self.flash(f"Copied {self.selected} to the clipboard.")

    def clear(self, keep_first):
        with core.lock:
            n = len(core.targets)
        if not n or (keep_first and n == 1):
            return
        what = "every target except #1" if keep_first else "ALL targets"
        if not messagebox.askyesno(APP, f"Remove {what}?", parent=self.root):
            return
        gone = core.clear(keep_first)
        core.save()
        self.log(f"cleared {gone} target(s)", GREY)

    def set_interval(self):
        core.INTERVAL = self.interval.get()
        self.log(f"ping interval set to {core.INTERVAL:g}s", AMBER)
        self.persist()

    def set_slow(self):
        ms = self.slow_ms.get()
        self.log(f"slow threshold {'set to %d ms' % ms if ms else 'off'}", AMBER)
        self.persist()

    def host_info(self):
        host = self.selected
        if not host:
            self.flash("Select a target first.")
            return
        win = self.info_windows.get(host)
        if win and win.winfo_exists():
            win.deiconify()
            win.lift()
            return
        self.info_windows[host] = HostInfo(self, host)

    def host_stats(self, host):
        """Snapshot of what the monitor knows about a host, for the Host Info window."""
        with core.lock:
            t = core.targets.get(host)
            t = dict(t) if t else None
        if not t:
            return None
        vals = [v for up, v in self.samples.get(host, ()) if up and v is not None]
        steps = [abs(b - a) for a, b in zip(vals, vals[1:])]
        return {"status": self.status_of(host, t)[0], "since": self.since.get(host),
                "sent": t["sent"], "lost": t["lost"], "last": t["ms"], "n": len(vals),
                "min": min(vals) if vals else None, "max": max(vals) if vals else None,
                "avg": sum(vals) / len(vals) if vals else None,
                "jitter": sum(steps) / len(steps) if steps else None,
                "outages": list(self.outages.get(host, [0, 0, 0]))}

    def apply_top(self):
        self.root.attributes("-topmost", self.on_top.get())
        self.top_button.set_down(self.on_top.get())
        self.persist()

    def toggle_top(self):
        self.on_top.set(not self.on_top.get())
        self.apply_top()
        self.flash("Always on top " + ("on." if self.on_top.get() else "off."))

    def persist(self):
        self.settings.update(interval=core.INTERVAL, on_top=self.on_top.get(),
                             beep=self.beep.get(), autostart=self.v_autostart.get(),
                             start_minimized=self.v_minimized.get(),
                             close_to_tray=self.v_close_tray.get(), notify=self.v_notify.get(),
                             check_updates=self.v_updates.get(), slow_ms=self.slow_ms.get(),
                             public_ip=self.v_wan.get(), auto_public_ip=self.v_wan_auto.get())
        save_settings(self.settings)

    def place_ok(self, what):
        """Ask before `what` is tied to an exe in Downloads or Temp, where it will not stay."""
        where = sys.executable.lower()
        if not getattr(sys, "frozen", False) or not ("\\downloads\\" in where or "\\temp\\" in where):
            return True
        return messagebox.askyesno(
            APP, f"PingMon is running from\n{sys.executable}\n\n"
                 f"The {what} will point to exactly this file. If you move or delete it "
                 "later, it stops working.\n\n"
                 "Better: move PingMon.exe to a fixed folder first "
                 "(e.g. %LOCALAPPDATA%\\PingMon).\n\nContinue anyway?",
            parent=self.root)

    def toggle_shortcut(self):
        on = self.v_shortcut.get()
        if on and not self.place_ok("Start menu entry"):
            self.v_shortcut.set(False)
            return
        try:
            shortcut_set(on)
        except OSError as e:
            messagebox.showerror(APP, f"Could not change the Start menu entry:\n{e}", parent=self.root)
            self.v_shortcut.set(shortcut_exists())
            return
        self.log("added to the Start menu" if on else "removed from the Start menu", AMBER)

    def toggle_autostart(self):
        on = self.v_autostart.get()
        if on and not self.place_ok("autostart entry"):
            self.v_autostart.set(False)
            return
        try:
            autostart_set(on)
        except OSError as e:
            messagebox.showerror(APP, f"Could not change autostart:\n{e}", parent=self.root)
            self.v_autostart.set(autostart_get() is not None)
            return
        self.log("start with Windows " + ("enabled" if on else "disabled"), AMBER)
        self.persist()

    def toggle_wan(self):
        self.wan_on = self.v_wan.get()
        lbl = self.status["wan"]
        if self.wan_on:
            lbl.pack(side="right", padx=(0, 2), pady=(0, 2), before=self.status["msg"])
            if self.wan_auto:
                self.refresh_wan()
        else:
            lbl.pack_forget()
        self.persist()

    def toggle_wan_auto(self):
        self.wan_auto = self.v_wan_auto.get()
        if self.wan_auto and not self.wan_on:   # nothing to see without the field
            self.v_wan.set(True)
            self.toggle_wan()
        elif self.wan_auto:
            self.refresh_wan()
        self.persist()

    def watch_wan(self):
        """Public IP for the status bar, on a click or Check Now. Only with Check Public IP Automatically
        also at start, every WAN_EVERY s and at once when this PC's own address towards the internet
        changes (other network, VPN up or down); without it such a change just clears the old answer."""
        local, due, wait, places, place_due = None, 0.0, WAN_RETRY, {}, {}
        while not core.stop.is_set():
            here = local_address("1.1.1.1")     # asks the routing table, sends nothing
            kicked = self.wan_kick.is_set()
            if kicked:      # also when the field is hidden meanwhile, or wait() below never waits
                self.wan_kick.clear()
            if not self.wan_auto and not kicked:
                if here != local:
                    local = here
                    self.events.put(("wan_idle",))
            elif self.wan_on and (kicked or here != local or time.monotonic() >= due):
                local = here
                try:
                    addr = public_ip()
                except Exception:
                    self.events.put(("wan", None, None))
                    due = time.monotonic() + wait
                    wait = min(wait * 2, WAN_EVERY)     # 30 s, 1, 2, 4, then every 5 min
                else:
                    wait = WAN_RETRY
                    # ipinfo.io once per new address; after a failure again in 30 min or on Check Now
                    if addr not in places and (kicked or time.monotonic() >= place_due.get(addr, 0)):
                        try:
                            places[addr] = ip_place(addr)
                        except Exception:
                            place_due[addr] = time.monotonic() + WAN_PLACE_RETRY
                    self.events.put(("wan", addr, places.get(addr, {})))
                    due = time.monotonic() + WAN_EVERY
            self.wan_kick.wait(WAN_POLL)

    def refresh_wan(self):
        self.wan_texts = self.WAN_CHECKING
        self.wan_kick.set()

    def show_wan(self, addr, place):
        self.wan_ok = bool(addr)
        if not self.wan_on:
            return
        if not addr:
            self.wan_texts = ["Public IP: no answer", "no answer"]
            return
        where = ", ".join(p for p in (place.get("city"), place.get("country")) if p)
        shown = addr + (f" - {where}" if where else "")
        country = place.get("country")
        self.wan_texts = list(dict.fromkeys([f"Public IP {shown}", shown, f"{addr} - {country}" if country
                                             else addr, addr]))
        if not self.wan:
            self.log(f"public IP {shown}", AMBER)
        elif addr != self.wan[0]:
            self.log(f"public IP now {shown} (was {self.wan[0]})", AMBER)
        self.wan = (addr, place)

    def wan_popup(self, event):
        """Click on the public IP: where it is and whose network, Copy, Check Now. The first click checks."""
        if self.wan_texts is self.WAN_IDLE and event.num == 1:
            self.refresh_wan()
            return
        m, place = self.wan_menu, self.wan[1] if self.wan_ok else {}
        m.delete(0, "end")
        for line in (", ".join(p for p in (place.get("city"), place.get("region"),
                                           place.get("country")) if p), place.get("org")):
            if line:
                m.add_command(label=line, state="disabled")
        if m.index("end") is not None:
            m.add_separator()
        m.add_command(label="Copy Public IP", command=self.copy_wan,
                      state="normal" if self.wan_ok else "disabled")
        m.add_command(label="Check Now", command=self.refresh_wan)
        m.add_checkbutton(label="Check Automatically", variable=self.v_wan_auto, command=self.toggle_wan_auto)
        m.tk_popup(event.x_root, event.y_root)

    def quiet_update_check(self):
        time.sleep(10)      # after a Windows logon the network may not be up yet
        try:
            tag = latest_release()
        except Exception:
            return
        if version_tuple(tag) > version_tuple(VERSION):
            self.events.put(("update", tag))

    # ---- tray / window ---------------------------------------------------

    def start_tray(self):
        if not pystray:
            return
        menu = pystray.Menu(
            pystray.MenuItem(f"Open {APP}", lambda: self.events.put("show"), default=True),
            pystray.MenuItem("Mini Mode", lambda: self.events.put("mini")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Exit", lambda: self.events.put("quit")))
        try:
            self.tray = pystray.Icon(APP, tray_image(False), APP, menu)
            self.tray.run_detached()
        except Exception as e:      # no tray on this desktop: the window just behaves normally
            self.tray = None
            self.log(f"no system tray available ({e.__class__.__name__})", GREY)

    def notify(self, msg):
        if self.tray and self.v_notify.get() and getattr(self.tray, "HAS_NOTIFICATION", False):
            try:
                self.tray.notify(msg, APP)
            except Exception:
                pass

    def listen(self):
        """Second-instance requests: answer and bring this window up."""
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(2)
                    if conn.recv(32).startswith(b"pingmon-show"):
                        conn.sendall(b"ok")
                        self.events.put("show")
                except OSError:
                    pass

    def on_close(self):
        if self.tray and self.v_close_tray.get():
            self.root.withdraw()
            if not self.told_tray:
                self.told_tray = True
                if getattr(self.tray, "HAS_NOTIFICATION", False):
                    self.tray.notify(f"{APP} keeps monitoring in the background. "
                                     "Right-click the tray icon to exit.", APP)
        else:
            self.quit()

    def enter_mini(self):
        if not self.mini:
            self.mini = MiniBar(self)
            self.root.withdraw()
            self.settings["mini"] = True
            self.persist()

    def close_mini(self):
        if self.mini:
            self.mini.destroy()
            self.mini = None
            self.settings["mini"] = False
            self.persist()

    def show_window(self):
        self.close_mini()
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.attributes("-topmost", True)      # Windows won't raise a window otherwise
        self.root.after(200, lambda: self.root.attributes("-topmost", self.on_top.get()))
        self.root.focus_force()

    def import_targets(self):
        path = filedialog.askopenfilename(parent=self.root, title="Import Targets",
                                          filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:    # utf-8-sig: Notepad likes to start files with a BOM
            with open(path, encoding="utf-8-sig", errors="replace") as fh:
                hosts = [tok for line in fh for tok in line.split("#", 1)[0].split()]
        except OSError as e:
            messagebox.showerror(APP, f"Could not read the file:\n{e}", parent=self.root)
            return
        n = sum(1 for h in hosts if core.add(h))
        core.save()
        self.log(f"imported {n} target(s) from {os.path.basename(path)}", AMBER)

    def export_targets(self):
        path = filedialog.asksaveasfilename(parent=self.root, title="Export Targets",
                                            defaultextension=".txt",
                                            filetypes=[("Text files", "*.txt")])
        if not path:
            return
        with core.lock:
            hosts = list(core.targets)
        try:
            with open(path, "w") as fh:
                fh.write("\n".join(hosts) + "\n")
        except OSError as e:
            messagebox.showerror(APP, f"Could not write the file:\n{e}", parent=self.root)
            return
        self.flash(f"Exported {len(hosts)} target(s).")

    def quit(self):
        core.stop.set()
        core.save()
        self.persist()
        if self.tray:
            try:
                self.tray.stop()
            except Exception:
                pass
        if self.server:
            self.server.close()
        self.root.destroy()

    def restart(self):
        """Start the exe an update just put in place, then quit."""
        if self.server:     # free the single-instance port, or the new one would only show us
            self.server.close()
            self.server = None
        try:
            subprocess.Popen([sys.executable, "--updated"], cwd=os.path.dirname(sys.executable),
                             env=clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError as e:
            messagebox.showerror(APP, f"The update is installed, but {APP} could not restart:\n{e}\n\n"
                                      f"Start {APP} again by hand.", parent=self.root)
        self.quit()

    # ---- list interaction ----------------------------------------------

    def list_yview(self, *args):
        self.list.yview(*args)
        # when all rows fit, Tk still lets the canvas scroll up past its top,
        # which opens an empty gap under the header
        if self.list.canvasy(0) < 0:
            self.list.yview_moveto(0)
        self.refresh()      # draw the rows that just came into view

    def row_at(self, y):
        i = int(self.list.canvasy(y) // self.row_h)
        return self.rows[i] if 0 <= i < len(self.rows) else None

    def see_row(self, i):
        """Scroll the list just far enough that row i is in view."""
        c = self.list
        total = len(self.rows) * self.row_h + 4
        top, bot = i * self.row_h, (i + 1) * self.row_h
        view = c.canvasy(0)
        if top < view:
            c.yview_moveto(top / total)
        elif bot > view + c.winfo_height():
            c.yview_moveto((bot - c.winfo_height()) / total)

    def on_click(self, event):
        self.list.focus_set()
        host = self.row_at(event.y)
        if host:
            self.selected = host
            self.refresh()

    def on_context(self, event):
        host = self.row_at(event.y)
        if host:
            self.selected = host
            self.refresh()
            self.ctx.tk_popup(event.x_root, event.y_root)

    def move_sel(self, delta):
        if not self.rows or self.root.focus_get() is self.entry:
            return
        i = self.rows.index(self.selected) if self.selected in self.rows else -1
        i = max(0, min(len(self.rows) - 1, i + delta))
        self.selected = self.rows[i]
        self.see_row(i)
        self.refresh()

    # ---- log / status ---------------------------------------------------

    def log(self, text, colour=GREEN):
        t = self.logbox
        t.configure(state="normal")
        new = "" if t.compare("end-1c", "==", "1.0") else "\n"     # no empty last line below the newest
        t.insert("end", f"{new}{datetime.now():%H:%M:%S}  {text}", text_tag(t, colour, 10))
        lines = int(t.index("end-1c").split(".")[0])
        if lines > LOG_LINES:
            t.delete("1.0", f"{lines - LOG_LINES + 1}.0")
        t.see("end")
        t.configure(state="disabled")

    def clear_log(self):
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    def flash(self, msg):
        self.status["msg"].config(text=msg)
        self.root.after(4000, lambda: self.status["msg"].config(text="")
                        if self.status["msg"].cget("text") == msg else None)

    # ---- periodic refresh ----------------------------------------------

    def tick(self):
        while not self.events.empty():
            ev = self.events.get_nowait()
            if ev == "quit":
                self.quit()
                return
            if ev == "show":
                self.show_window()
            elif ev == "mini":
                self.enter_mini()
            elif ev[0] == "update":
                self.log(f"version {ev[1].lstrip('vV')} is available - Help > Check for Updates",
                         AMBER)
            elif ev[0] == "wan":
                self.show_wan(*ev[1:])
            elif ev[0] == "wan_idle":
                self.wan_ok, self.wan_texts = False, self.WAN_IDLE
        with core.lock:
            items = [(h, dict(t, hist=list(t["hist"]))) for h, t in core.targets.items()]
        live = {h for h, _ in items}
        for d in (self.samples, self.last_checked, self.alarm, self.since, self.outages,
                  self.counts, self.names):
            for gone in set(d) - live:
                del d[gone]

        for host, t in items:
            if host not in self.names and host not in self.resolving:
                self.resolving.add(host)
                self.resolver.submit(self.resolve, host)
            if t["checked"] and t["checked"] != self.last_checked.get(host):
                self.last_checked[host] = t["checked"]
                self.counts[host] = self.counts.get(host, 0) + 1
                self.samples.setdefault(host, deque(maxlen=GRAPH_POINTS)).append(
                    (t["up"], t["ms"] if t["up"] else None))
                self.transition(host, t)

        if self.selected not in live:
            self.selected = items[0][0] if items else None
        self.items = items
        self.refresh()
        if self.mini:
            self.mini.draw(items)
        self.update_status()
        self.root.after(REFRESH_MS, self.tick)

    def refresh(self):
        """Redraw list and graph, each only if something it shows changed: samples come
        once per interval, ticks four times a second."""
        if self.root.state() in ("withdrawn", "iconic"):    # tray or taskbar: only the status matters
            return
        items, sel, slow, c, g = self.items, self.selected, self.slow_ms.get(), self.list, self.graph
        key = (tuple((h, t["checked"]) for h, t in items), tuple(self.names.get(h) for h, _ in items),
               sel, slow, c.winfo_width(), c.winfo_height(), c.canvasy(0))
        if key != self.list_key:
            self.list_key = key
            self.draw_list()
        key = (sel, self.counts.get(sel), slow, g.winfo_width(), g.winfo_height())
        if key != self.graph_key:
            self.graph_key = key
            self.draw_graph()

    def resolve(self, host):
        self.names[host] = dns_name(host)
        self.resolving.discard(host)

    def transition(self, host, t):
        """Event log, toast and beep for a fresh sample. One lost ping is only noted;
        DOWN_AFTER in a row make the host DOWN."""
        streak = 0
        for ok in reversed(t["hist"]):
            if ok:
                break
            streak += 1
        prev = self.alarm.get(host)     # None = not judged yet, True = DOWN, False = up
        if t["up"]:
            if prev:
                secs = (t["since"] - self.since[host]).total_seconds()
                o = self.outages.setdefault(host, [0, 0.0, 0.0])
                o[0] += 1
                o[1] = max(o[1], secs)
                o[2] += secs
                self.log(f"{host:<16} UP    after {fmt_dur(secs)} down (rtt {t['rtt']})", GREEN)
                self.notify(f"{host} is back UP after {fmt_dur(secs)} ({t['rtt']})")
            if prev is not False:
                self.since[host] = t["since"]
            self.alarm[host] = False
        elif streak >= DOWN_AFTER:
            if not prev:
                self.since[host] = t["since"]       # the first ping of this run that got lost
                self.alarm[host] = True
                if prev is None:
                    self.log(f"{host:<16} DOWN  no reply since start", RED)
                else:
                    self.log(f"{host:<16} DOWN  ** {streak} pings lost **", RED)
                    self.notify(f"{host} is DOWN - no reply")
                    if self.beep.get():
                        self.root.bell()
        elif prev is False:
            self.log(f"{host:<16} LOST  {streak} ping{'s' if streak > 1 else ''}, no reply", AMBER)

    def status_of(self, host, t):
        """(label, colour) of a target as the list shows it."""
        if t["up"] is None:
            return "...", GREY
        if self.alarm.get(host):
            return "DOWN", RED
        if not t["up"]:
            return "LOST", AMBER
        slow = self.slow_ms.get()
        if slow and t["ms"] is not None and t["ms"] > slow:
            return "SLOW", YELLOW
        return "UP", GREEN

    def update_status(self):
        items = self.items
        down = sum(1 for h, _ in items if self.alarm.get(h))
        up = sum(1 for h, t in items if t["up"] is not None and not self.alarm.get(h))
        sent = sum(t["sent"] for _, t in items)
        lost = sum(t["lost"] for _, t in items)
        s, f = self.status, self.ui_font
        hint = "Ready - Target box takes IPs, hostnames, host:port or CIDRs"
        idle = hint if f.measure(hint) + 8 <= s["msg"].winfo_width() else "Ready"
        if s["msg"].cget("text") in ("", hint, "Ready") and s["msg"].cget("text") != idle:
            s["msg"].config(text=idle)      # the hint only where it fits, never cut off
        for key, opts in (("targets", {"text": f"{len(items)} targets"}),
                          ("up", {"text": f"{up} up"}),
                          ("down", {"text": f"{down} down", "fg": "#a00000" if down else "black"}),
                          ("loss", {"text": f"Lost {lost}/{sent} ({core.pct(lost, sent)})"}),
                          ("interval", {"text": f"Interval {core.INTERVAL:g}s"}),
                          ("clock", {"text": datetime.now().strftime("%H:%M:%S")})):
            # a field grows with its text instead of cutting it off
            opts["width"] = max(self.STATUS_WIDTHS[key], -(-f.measure(opts["text"]) // f.measure("0")) + 1)
            changed = {k: v for k, v in opts.items() if s[key].cget(k) != v}
            if changed:     # Tk repaints a widget on every configure, even with the same text
                s[key].config(**changed)
        self.fit_wan()
        title = f"{APP} - {up}/{len(items)} up"
        if down:
            title += f" - {down} DOWN"
        if self.root.title() != title:      # Windows repaints caption and taskbar button on each set
            self.root.title(title)
        if self.tray and (bool(down), title) != self.tray_state:
            self.tray_state = (bool(down), title)
            self.tray.icon = tray_image(bool(down))
            self.tray.title = title

    def fit_wan(self):
        """The public IP field shows the fullest text that fits next to the other fields."""
        s, f = self.status, self.ui_font
        if not self.wan_on:
            return
        others = sum(w.winfo_reqwidth() + 2 for k, w in s.items() if k not in ("wan", "msg"))
        room = s["wan"].master.winfo_width() - others - self.grip - f.measure("Ready") - 24
        text = next((t for t in self.wan_texts if f.measure(t) + 10 <= room), self.wan_texts[-1])
        if s["wan"].cget("text") != text:
            s["wan"].config(text=text)

    def draw_list(self):
        c = self.list
        c.delete("all")
        f = self.mono
        cw = f.measure("0")
        lh = f.metrics("linespace")
        self.row_h = lh + 4
        items = getattr(self, "items", [])
        self.rows = [h for h, _ in items]
        cell = cw - 1
        avail = c.winfo_width()

        # every column as wide as its longest value, nothing is cut off. The loss strip takes what
        # is left (at least 20 pings); DNS comes last, so in a narrow window it is the one that
        # moves out of view - fully, never half - and the list scrolls sideways to it
        hostw = max([len(h) for h in self.rows] + [16])
        names = [self.names.get(h, "") for h in self.rows]
        dns = ("DNS", (max([len(n) for n in names] + [8]) + 2) * cw, "w")
        cols = [("#", max(4, len(str(len(items))) + 2) * cw, "e"), ("Host", (hostw + 2) * cw, "w"),
                ("Status", 9 * cw, "w"), ("RTT", 9 * cw, "e"), ("Loss", 7 * cw, "e"), ("Since", 11 * cw, "w")]
        base = sum(w for _, w, _ in cols)
        room = avail - base - 8 - 2 * cw        # 4 left margin, 4 spare at the right end
        fits = (room - dns[1]) // cell >= 20
        slots = max(20, min(GRAPH_POINTS, (room - dns[1] if fits else room) // cell))
        strip = slots * cell + 2 * cw
        if not fits:    # the strip reaches the right edge, so DNS starts just out of view
            strip = max(strip, avail - base - 3)
        cols += [(f"Last {slots} pings", strip, "w"), dns]
        width = max(avail, sum(w for _, w, _ in cols) + 8)
        if width > avail + 1:
            self.list_hsb.grid()
        else:
            self.list_hsb.grid_remove()

        y = 0
        view_top = c.canvasy(0)
        view_bot = view_top + c.winfo_height()
        for i, (host, t) in enumerate(items):
            top, bot = y + i * self.row_h, y + (i + 1) * self.row_h
            if bot < view_top or top > view_bot:    # only draw what is on screen
                continue
            mid = (top + bot) // 2
            status, fg = self.status_of(host, t)
            if host == self.selected:
                c.create_rectangle(0, top, width, bot - 1, fill=NAVY, outline="")
                c.create_rectangle(1, top, width - 1, bot - 2, outline=AMBER, dash=(1, 1))
            since = self.since.get(host) or t["since"]
            values = [str(i + 1), host, status, t["rtt"], core.pct(t["lost"], t["sent"]),
                      since.strftime("%H:%M:%S") if since else "-", None, names[i]]
            x = 4
            for (col, w, anchor), val in zip(cols, values):
                if val is None:     # loss strip: one cell per ping, newest on the right
                    seen = self.samples.get(host)
                    hist = [up for up, _ in seen][-slots:] if seen else t["hist"]
                    sx = x + (slots - len(hist)) * cell
                    for ok in hist:
                        c.create_rectangle(sx, top + 3, sx + cw - 3, bot - 4,
                                           fill=DIMGREEN if ok else RED, outline="")
                        sx += cell
                    x += w
                    continue
                tx = x + w - cw if anchor == "e" else x
                colour = fg
                if col == "Status":
                    c.create_oval(tx, mid - 4, tx + 8, mid + 4, fill=fg, outline=DARK)
                    if status in ("UP", "SLOW"):
                        c.create_oval(tx + 2, mid - 2, tx + 4, mid, fill="#ffffff", outline="")
                    tx += 12
                elif col == "DNS" and host != self.selected:
                    colour = DIMGREEN if fg == GREEN else fg
                c.create_text(tx, mid, text=val, anchor=anchor, font=f, fill=colour)
                x += w

        if not items:
            c.create_text(20, 10, anchor="nw", font=f, fill=DIMGREEN, width=max(avail - 40, 100),
                          text="No targets.  Type an address into the Target box and press Enter.")

        head = self.list_head
        head.delete("all")
        x = 0
        for i, (name, w, anchor) in enumerate(cols):
            ww = w + 4 if i == 0 else w
            if i == len(cols) - 1:
                ww = width - x
            bevel(head, x, 0, x + ww, self.header_h)
            tx = x + ww - 6 if anchor == "e" else x + 6
            head.create_text(tx, self.header_h // 2, text=name, anchor=anchor, font=self.ui_font, fill=DARK)
            x += ww
        head.configure(scrollregion=(0, 0, width, self.header_h))
        c.configure(scrollregion=(0, 0, width, len(items) * self.row_h + 4))
        head.xview_moveto(c.xview()[0])

    def draw_graph(self):
        g = self.graph
        g.delete("all")
        w, h = g.winfo_width(), g.winfo_height()
        if w < 20 or h < 20:
            return
        host = self.selected
        # the group box title shrinks to what fits instead of being cut off by the box
        titles = [f" RTT History - {host} ", f" {host} "] if host else []
        room = self.graph_box.winfo_width() - 24
        title = next((t for t in titles if self.ui_font.measure(t) <= room), " RTT History ")
        if self.graph_box.cget("text") != title:
            self.graph_box.config(text=title)
        step = 12
        # the last GRAPH_WINDOW samples always span the full width, whatever the window size
        dx = (w - 4) / (GRAPH_WINDOW - 1)
        # Task-Manager style: the grid scrolls left with every sample
        shift = int(self.counts.get(host, 0) * dx) % step
        for gx in range(w - shift, -1, -step):
            g.create_line(gx, 0, gx, h, fill=GRID)
        for gy in range(h, -1, -step):
            g.create_line(0, gy, w, gy, fill=GRID)
        if not host:
            return
        pts = list(self.samples.get(host, ()))[-GRAPH_WINDOW:]
        values = [v for up, v in pts if up and v is not None]
        top = max(values + [10.0]) * 1.25
        poly = []
        for i, (up, v) in enumerate(reversed(pts)):
            x = w - 2 - i * dx
            if x < 0:
                break
            if up:
                poly.append((x, h - 2 - (v / top) * (h - 14)))
            else:
                g.create_rectangle(x - max(1, dx / 2), 0, x + max(1, dx / 2), h,
                                   fill=DIMRED, outline="")
                if len(poly) > 1:
                    g.create_line(*[c for p in poly for c in p], fill=GREEN)
                poly = []
        if len(poly) > 1:
            g.create_line(*[c for p in poly for c in p], fill=GREEN)
        elif poly:
            g.create_rectangle(poly[0][0] - 1, poly[0][1] - 1, poly[0][0] + 1,
                               poly[0][1] + 1, fill=GREEN, outline="")
        f = self.small_mono
        slow = self.slow_ms.get()
        if slow and slow < top:
            sy = h - 2 - (slow / top) * (h - 14)
            g.create_line(0, sy, w, sy, fill=DIMYELLOW, dash=(4, 3))
            label(g, w - 4, sy - 2, f"slow {slow} ms", "se", DIMYELLOW, f)
        scale = label(g, 4, 3, f"{top:.0f} ms", "nw", GREEN, f)
        label(g, 4, h - 3, "0", "sw", GREEN, f)
        if values:
            stats = (f"min {min(values):.1f}  avg {sum(values) / len(values):.1f}  max {max(values):.1f} ms",
                     f"avg {sum(values) / len(values):.1f}  max {max(values):.1f} ms",
                     f"avg {sum(values) / len(values):.1f} ms")
            room = w - 4 - g.bbox(scale)[2] - 12      # never on top of the scale on the left
            text = next((t for t in stats if f.measure(t) <= room), None)
            if text:
                label(g, w - 4, 3, text, "ne", GREEN, f)


def main():
    if sys.platform == "win32":
        try:   # crisp fonts on high-DPI screens instead of blurry bitmap scaling
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    server = claim_instance()
    if server is None:      # an existing PingMon was asked to show itself
        return
    root = tk.Tk()
    App(root, server or None)
    root.mainloop()
    os._exit(0)     # never linger as an invisible process if the tray thread hangs


if __name__ == "__main__":
    main()
