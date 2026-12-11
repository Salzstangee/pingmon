# Copyright (c) 2026 Salzstangee - MIT License, see LICENSE
"""The ping engine behind PingMon for Windows (pingmon_gui.pyw).

A worker thread pings every target once per INTERVAL, all in parallel: ICMP echo, or a TCP connect
for host:port. Results go into `targets` under `lock`; the list itself lives in ~/.pingmon_targets.
"""

import ipaddress
import os
import platform
import re
import socket
import struct
import subprocess
import threading
import time
from collections import deque
from datetime import datetime

INTERVAL = 1.0          # seconds between ping rounds
TIMEOUT = 1             # seconds to wait for a reply
SCAN_WORKERS = 64       # parallel pings while sweeping a network
MAX_SCAN_HOSTS = 1024   # refuse to sweep anything bigger (/22)
HISTORY = 30            # ping results kept per host for the loss graph
STATE_FILE = os.path.expanduser("~/.pingmon_targets")

IS_WINDOWS = platform.system().lower() == "windows"
IS_MAC = platform.system().lower() == "darwin"
PAYLOAD = b"abcdefghijklmnopqrstuvwabcdefghi"     # the 32 bytes Windows ping sends

targets = {}            # host -> dict(up, rtt, ms, since, checked, hist, sent, lost)
lock = threading.Lock()
stop = threading.Event()


# Windows: ICMP straight through iphlpapi instead of one ping.exe process per probe
_icmp = None
if IS_WINDOWS:
    try:
        import ctypes
        from ctypes import wintypes

        class _IpOptions(ctypes.Structure):
            _fields_ = [("Ttl", ctypes.c_ubyte), ("Tos", ctypes.c_ubyte),
                        ("Flags", ctypes.c_ubyte), ("OptionsSize", ctypes.c_ubyte),
                        ("OptionsData", ctypes.c_void_p)]

        class _EchoReply(ctypes.Structure):
            _fields_ = [("Address", ctypes.c_ulong), ("Status", ctypes.c_ulong),
                        ("RoundTripTime", ctypes.c_ulong), ("DataSize", ctypes.c_ushort),
                        ("Reserved", ctypes.c_ushort), ("Data", ctypes.c_void_p),
                        ("Options", _IpOptions)]

        _icmp = ctypes.WinDLL("iphlpapi.dll")
        _icmp.IcmpCreateFile.restype = wintypes.HANDLE
        _icmp.IcmpSendEcho.argtypes = [wintypes.HANDLE, ctypes.c_ulong, ctypes.c_void_p,
                                       wintypes.WORD, ctypes.POINTER(_IpOptions),
                                       ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        _icmp.IcmpSendEcho.restype = wintypes.DWORD
        _icmp.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
    except (ImportError, OSError, AttributeError):
        _icmp = None

_dns = {}               # host -> (expires, [(family, address), ...])
_dns_lock = threading.Lock()


def lookup(host):
    """Addresses of a host as [(family, address)], cached so a dead DNS can't stall every round."""
    now = time.monotonic()
    with _dns_lock:
        hit = _dns.get(host)
    if hit and hit[0] > now:
        return hit[1]
    try:
        infos = socket.getaddrinfo(host, None, 0, socket.SOCK_STREAM)
        addrs = [(fam, sa[0]) for fam, _, _, _, sa in infos if fam in (socket.AF_INET, socket.AF_INET6)]
    except (OSError, UnicodeError):
        addrs = []
    with _dns_lock:
        _dns[host] = (now + (30 if addrs else 10), addrs)
    return addrs


def split_port(target):
    """'host:443' or '[v6]:443' -> (host, 443); anything else -> (target, None)."""
    if target.startswith("["):
        host, sep, port = target[1:].partition("]:")
    else:
        host, sep, port = target.rpartition(":")
        if ":" in host:         # a bare IPv6 address, not host:port
            return target, None
    if sep and host and port.isdigit() and 0 < int(port) < 65536:
        return host, int(port)
    return target, None


def _icmp_echo(addr, size, df, timeout):
    """One echo through IcmpSendEcho: no process to start, no console text to decode."""
    data = (PAYLOAD * (size // len(PAYLOAD) + 1))[:size]
    opts = _IpOptions(Ttl=128, Flags=2) if df else None       # 2 = IP_FLAG_DF
    buf = ctypes.create_string_buffer(ctypes.sizeof(_EchoReply) + size + 64)
    handle = _icmp.IcmpCreateFile()
    if handle in (None, ctypes.c_void_p(-1).value):
        return False, None, None
    try:
        n = _icmp.IcmpSendEcho(handle, struct.unpack("<L", socket.inet_aton(addr))[0],
                               data, len(data), ctypes.byref(opts) if opts else None,
                               buf, len(buf), int(timeout * 1000))
    finally:
        _icmp.IcmpCloseHandle(handle)
    reply = _EchoReply.from_buffer_copy(buf)
    if not n or reply.Status != 0:      # 0 = IP_SUCCESS; else unreachable, TTL expired, too big
        return False, None, None
    return True, float(reply.RoundTripTime), reply.Options.Ttl


def _ping_exe(host, size, df, timeout):
    """One echo via the system ping binary: Linux/macOS, and IPv6 on Windows."""
    extra = {}
    if IS_WINDOWS:
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), "-l", str(size)]
        cmd += ["-f"] if df else []
        extra["creationflags"] = 0x08000000   # CREATE_NO_WINDOW: no console flash in the GUI
        extra["encoding"] = "oem"             # ping writes the console codepage (cp850: "ausgeführt")
    elif IS_MAC:                              # macOS takes -W in milliseconds
        cmd = ["ping", "-c", "1", "-W", str(int(timeout * 1000)), "-s", str(size)]
        cmd += ["-D"] if df else []
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, int(timeout))), "-s", str(size)]
        cmd += ["-M", "do"] if df else []
    try:
        # stdin=DEVNULL: a windowed exe has no valid stdin handle to inherit
        res = subprocess.run(cmd + [host], stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, errors="replace", timeout=timeout + 3, **extra)
    except (subprocess.TimeoutExpired, OSError):
        return False, None, None
    out = res.stdout
    # parse "time=12.3 ms" / "time<1ms" / German "Zeit=12ms"; Windows exits 0 even on
    # "Destination host unreachable", so only a line with a time or a TTL counts as a reply
    m = re.search(r"(?:time|zeit)\s*([=<])\s*([\d.]+)", out, re.IGNORECASE)
    ttl = re.search(r"ttl[=:]\s*(\d+)", out, re.IGNORECASE)
    if res.returncode != 0 or not (m or ttl):
        return False, None, None
    rtt = (0.0 if m.group(1) == "<" else float(m.group(2))) if m else None
    return True, rtt, ttl and int(ttl.group(1))


def echo(host, size=32, df=False, timeout=TIMEOUT):
    """One ICMP echo: (ok, rtt_ms, reply_ttl). rtt 0.0 means under 1 ms (Windows resolution)."""
    addrs = lookup(host)
    if not addrs:               # unresolvable: don't make ping wait for the same DNS failure
        return False, None, None
    v4 = [a for fam, a in addrs if fam == socket.AF_INET]
    if _icmp and v4:
        try:
            return _icmp_echo(v4[0], size, df, timeout)
        except (OSError, ValueError, ctypes.ArgumentError):
            pass
    return _ping_exe(host, size, df, timeout)


def tcp_ping(host, port, timeout=TIMEOUT):
    """TCP connect time to host:port, for hosts that drop ICMP: (ok, rtt_ms)."""
    for fam, addr in lookup(host)[:2]:
        start = time.perf_counter()
        try:
            with socket.socket(fam, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect((addr, port))
        except OSError:
            continue
        return True, (time.perf_counter() - start) * 1000
    return False, None


def probe(target):
    """(ok, rtt_ms) for one target: ICMP echo, or a TCP connect for host:port."""
    host, port = split_port(target)
    if port:
        return tcp_ping(host, port)
    return echo(host)[:2]


def fmt_rtt(ms):
    if ms is None:
        return "-"
    return "<1ms" if ms == 0 else f"{ms:.1f}ms"


def ping(host):
    """Return (ok, rtt_ms_string)."""
    ok, ms = probe(host)
    return ok, fmt_rtt(ms) if ok else "-"


def check(host):
    ok, ms = probe(host)
    now = datetime.now()
    with lock:
        t = targets.get(host)
        if t is None:
            return
        if t["up"] is not ok:
            t["since"] = now
        t["up"] = ok
        t["rtt"] = fmt_rtt(ms) if ok else "-"
        t["ms"] = ms if ok else None
        t["checked"] = now
        t["hist"].append(ok)
        t["sent"] += 1
        if not ok:
            t["lost"] += 1


def worker():
    while not stop.is_set():
        with lock:
            hosts = list(targets)
        if hosts:
            threads = [threading.Thread(target=check, args=(h,), daemon=True)
                       for h in hosts]
            for th in threads:
                th.start()
            for th in threads:
                th.join()
        stop.wait(INTERVAL)


def add(host):
    with lock:
        if host in targets:
            return False
        targets[host] = {"up": None, "rtt": "-", "ms": None, "since": None, "checked": None,
                         "hist": deque(maxlen=HISTORY), "sent": 0, "lost": 0}
    threading.Thread(target=check, args=(host,), daemon=True).start()
    return True


def expand(token):
    """Return the addresses of a CIDR token, or None if it isn't one."""
    if "/" not in token:
        return None
    try:
        net = ipaddress.ip_network(token, strict=False)
    except ValueError:
        return None
    # .hosts() drops network/broadcast; it is empty for a single-address /32
    return [str(h) for h in net.hosts()] or [str(net.network_address)]

def remove(key):
    with lock:
        if key in targets:
            del targets[key]
            return key
        if key.isdigit():
            hosts = list(targets)
            i = int(key) - 1
            if 0 <= i < len(hosts):
                host = hosts[i]
                del targets[host]
                return host
    return None


def clear(keep_first=True):
    """Drop every target, optionally keeping the first one. Returns how many went."""
    with lock:
        hosts = list(targets)
        doomed = hosts[1:] if keep_first else hosts
        for host in doomed:
            del targets[host]
    return len(doomed)


def pct(lost, sent):
    """Loss as a short string; never rounds a real loss down to 0%."""
    if not sent:
        return "-"
    share = 100.0 * lost / sent
    if lost and share < 1:
        return "<1%"
    return f"{share:.0f}%"

def load():
    try:
        with open(STATE_FILE) as fh:
            for line in fh:
                host = line.strip()
                if host and not host.startswith("#"):
                    add(host)
    except FileNotFoundError:
        pass


def save():
    with lock:
        hosts = list(targets)
    try:
        with open(STATE_FILE, "w") as fh:
            fh.write("\n".join(hosts) + "\n")
    except OSError:
        pass
