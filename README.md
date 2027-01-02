# PingMon

A free ping monitor for Windows. It watches many hosts at once, shows who is up, slow or down, and tells
you when one drops out. One portable exe in the Win9x look, no install, no admin rights.

**[Download PingMon.exe](https://github.com/Salzstangee/pingmon/releases/latest/download/PingMon.exe)** ·
[Try it in your browser](https://sonnleitner-it.de/en/pingmon.html) ·
[Manual](docs/manual.md) ·
[Deutsch](https://sonnleitner-it.de/pingmon.html)

![PingMon, a ping monitor for Windows: host list with status, round-trip time and lost pings, RTT graph and event log](docs/pingmon-gui.png)

## What it is good for

- **Is it the Wi-Fi, the router or the provider?** Add the *Local Network* and *Internet* presets and see
  which of them loses pings.
- **Rebooting or updating devices:** see when a switch, server or access point is gone and when it is back.
- **A fault that comes and goes:** leave it in the tray; the event log has the time of every lost ping.
- **What is on this network?** Sweep `192.168.1.0/24` and keep only the addresses that answer.

## Compared with `ping` on the command line

| | `ping -t` | PingMon |
|---|---|---|
| Hosts at once | one per window | a whole list |
| Time of an outage | not shown | in the event log, with its length |
| Alert | none | beep, tray notification, red tray icon |
| History | lines of text | RTT graph and a bar for every ping |
| Hosts that block ping | no answer | TCP check with `host:port` |
| Already on every PC | yes | one file to download |

For one quick check, `ping` is all you need.

## Host Info and mini mode

Double-click a host for DNS, statistics, trace route, port scan and MTU search. Mini mode (Ctrl+M) is a
small list that stays on top of other windows.

<img src="docs/pingmon-hostinfo.png" width="560" alt="PingMon Host Info: DNS, ping statistics and trace route of one host"> <img src="docs/pingmon-mini.png" width="260" alt="PingMon mini mode: small always-on-top list with status and round-trip time">

## What PingMon does on a PC

For IT departments and anyone whose security software asks. PingMon runs as a normal user and
never needs admin rights. The exe is not signed yet; its SHA-256 is on the
[release page](https://github.com/Salzstangee/pingmon/releases/latest).

| | |
|---|---|
| On its own | pings the targets in the list (ICMP, or TCP for `host:port`) and looks up their DNS names; asks github.com for a new version at startup (*Settings → Check for Updates on Startup*) |
| Only when asked | network sweep, port scan, `tracert`, public IP (api.ipify.org, else checkip.amazonaws.com or ipv4.icanhazip.com; ipinfo.io), download of an update from github.com |
| Files | `~/.pingmon_targets`, `~/.pingmon_settings.json`; an update replaces `PingMon.exe` itself; being a single file, the exe unpacks to `%TEMP%\_MEI...` while it runs |
| Start menu | a `PingMon` shortcut, only with *Settings → Add to Start Menu*; unticking it deletes it |
| Registry | `HKCU\...\Run\PingMon`, only with *Start with Windows* |
| Listens on | `127.0.0.1:47231`, so that a second start brings up the first window; not reachable from outside |

## Run from source and build

- Run: `pythonw pingmon_gui.pyw` (Windows) or `python3 pingmon_gui.pyw`, with `pingmon_engine.py`
  next to it; the tray needs `pip install pystray pillow`, everything else is standard library.
- `PingMon.exe` is built by GitHub Actions when code on `main` changes (download it from the run's
  artifacts) and attached to the release when a `v*` tag is pushed. Versions are
  `MAJOR.MINOR.PATCH`; the tag must equal `VERSION` in `pingmon_gui.pyw`, which the build checks.
- Build locally on Windows: `pip install pyinstaller pystray pillow`, then
  `pyinstaller --onefile --windowed --name PingMon --icon pingmon.ico --hidden-import pystray._win32 pingmon_gui.pyw`

## License

MIT, see [LICENSE](LICENSE): free to use, change and pass on, also commercially, as
long as the copyright notice stays. `PingMon.exe` additionally bundles Python (PSF
License), Tcl/Tk (BSD-style), Pillow (MIT-CMU) and pystray (LGPL-3.0); all of their
sources are public, and the exe can be rebuilt from this repo with any version of them.
