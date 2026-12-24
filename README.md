# PingMon

A free ping monitor for Windows in the Win9x look: a list of hosts with who is up, down or slow, since
when, the round-trip time and every lost ping, an RTT graph and an event log.
[Try it in your browser](https://sonnleitner-it.de/en/pingmon.html) with made-up values
([deutsch](https://sonnleitner-it.de/pingmon.html)).

![PingMon for Windows](docs/pingmon-gui.png)

Download: [PingMon.exe](https://github.com/Salzstangee/pingmon/releases/latest/download/PingMon.exe)
(single file, no install, no Python needed)

The Target box takes IP addresses, hostnames, `host:port` (checked by TCP connect, for hosts
that block ping) and networks like `10.20.30.0/24`, which are swept and only the addresses that
answer are added (up to a /22). Targets are kept one per line in `~/.pingmon_targets`; lines
starting with `#` are skipped when it is read, and the file is rewritten on every change.

One lost ping shows as orange **LOST** (and in the event log); two in a row make
the host **DOWN**: red, beep, tray notification, red tray icon. Yellow **SLOW**
marks replies above *View → Slow Threshold*. The DNS column fills itself in
(reverse name of an IP, address of a hostname). Double-click a host, or
right-click → *Host Info* (Alt+Enter), for where the pings go (address, next hop,
local address; works for offline hosts too), TTL with an OS guess, RTT/jitter/outage
statistics, DNS in both directions, and a trace route that runs alongside and gives
up after 3 silent hops. Two buttons there run on demand: *Scan Ports* tries 37 common
TCP ports (open, refused or silent, plus the banner of services that introduce
themselves), *Find MTU* searches for the largest IPv4 packet that gets through with
Don't Fragment set and names the usual suspects (1492 = PPPoE).

*Targets → Add Preset*: **Internet** adds Cloudflare, Google and Quad9 by IP, `google.com`
by name (DOWN only there means DNS trouble) and Cloudflare over IPv6 (left out when the PC
has no IPv6 route); **Local Network** adds this PC's default gateway and DNS servers.
Together they show whether a problem sits in the LAN, at the router or beyond.

Click **Public IP** in the status bar to see the address of the connection with city and
country, click again for region, provider and Copy. PingMon asks api.ipify.org for the address
and ipinfo.io where it is. *View → Check Public IP Automatically* (off by default) repeats that
every 5 minutes and at once when the PC changes networks (other Wi-Fi, VPN on or off), and logs
every change. For home connections the place is often just the provider's nearest hub.

**Mini mode** (*View → Mini Mode*, Ctrl+M, toolbar *Mini* or the tray menu) swaps the window
for a small always-on-top list: status, RTT and the last 12 pings per host, with a caption
that turns red while a host is down. Drag it anywhere; double-click a host or the caption
button for the full window. PingMon remembers where it was and starts in mini mode if you
quit in it.

**Settings** menu: *Start with Windows* (per-user `HKCU\...\Run` entry,
no admin), *Start Minimized to Tray*, *Close to Tray* (keeps monitoring in the
background) and *Tray Notification on Host Down*. The tray icon turns red while
a host is down; click it to open the window, right-click for Exit. Settings are
kept in `~/.pingmon_settings.json`. Starting PingMon a second time just brings
the running one to the front.

*Help → Check for Updates* compares with the latest release; *Update Now* downloads
it, swaps `PingMon.exe` in place and restarts (autostart keeps working). PingMon also
checks quietly at startup and notes a new version in the event log.

Put `PingMon.exe` in a fixed folder (e.g. `%LOCALAPPDATA%\PingMon`) before
enabling autostart, since the Run entry points at that exact path. On Windows 11
new tray icons sit behind the `^` arrow until you drag them out once.

The console version (`pingmon.py`) was dropped in 2.0.0; v1.7.0 is the last release with it.

## What PingMon does on a PC

For IT departments and anyone whose security software asks. PingMon runs as a normal user and
never needs admin rights. The exe is not signed yet; its SHA-256 is on the
[release page](https://github.com/Salzstangee/pingmon/releases/latest).

| | |
|---|---|
| On its own | pings the targets in the list (ICMP, or TCP for `host:port`) and looks up their DNS names; asks github.com for a new version at startup (*Settings → Check for Updates on Startup*) |
| Only when asked | network sweep, port scan, `tracert`, public IP (api.ipify.org, else checkip.amazonaws.com or ipv4.icanhazip.com; ipinfo.io), download of an update from github.com |
| Files | `~/.pingmon_targets`, `~/.pingmon_settings.json`; an update replaces `PingMon.exe` itself; being a single file, the exe unpacks to `%TEMP%\_MEI...` while it runs |
| Registry | `HKCU\...\Run\PingMon`, only with *Start with Windows* |
| Listens on | `127.0.0.1:47231`, so that a second start brings up the first window; not reachable from outside |

## Run from source and build

- Run: `pythonw pingmon_gui.pyw` (Windows) or `python3 pingmon_gui.pyw`, with `pingmon_engine.py`
  next to it; the tray needs `pip install pystray pillow`, everything else is standard library.
- `PingMon.exe` is built by GitHub Actions on every push to `main` (download it from the run's
  artifacts) and attached to the release when a `v*` tag is pushed. Versions are
  `MAJOR.MINOR.PATCH`; the tag must equal `VERSION` in `pingmon_gui.pyw`, which the build checks.
- Build locally on Windows: `pip install pyinstaller pystray pillow`, then
  `pyinstaller --onefile --windowed --name PingMon --icon pingmon.ico --hidden-import pystray._win32 pingmon_gui.pyw`

## License

MIT, see [LICENSE](LICENSE): free to use, change and pass on, also commercially, as
long as the copyright notice stays. `PingMon.exe` additionally bundles Python (PSF
License), Tcl/Tk (BSD-style), Pillow (MIT-CMU) and pystray (LGPL-3.0); all of their
sources are public, and the exe can be rebuilt from this repo with any version of them.
