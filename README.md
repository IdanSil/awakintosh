# Awakintosh

Keep a Mac awake for a bounded session, including with the lid closed, while allowing the display to sleep. A privileged launchd watchdog restores normal sleep if the session expires or its owning process disappears.

**Experimental macOS utility.** Awakintosh changes the system-wide `pmset disablesleep` setting. Review the code before granting administrator access. Keep a closed laptop on a ventilated surface; never run it in a bag.

## Requirements

- macOS with `pmset` and launchd; Linux and Windows are not supported.
- Python 3.9 or later at `/usr/bin/python3`. Apple's Command Line Tools provide it (`xcode-select --install`).
- Administrator access for installation and commands that inspect or manage sessions.

Hardware and macOS behavior can vary. The initial tool was exercised on macOS 26; older releases and other hardware are not yet independently validated. CI tests code behavior without changing actual power settings.

## Install

Download or clone this repository, review it, and run from the checkout:

```sh
./scripts/install.sh
```

This installs:

- `/usr/local/bin/awakintosh` — shared command-line launcher.
- `/Library/PrivilegedHelperTools/local.awakintosh/helper.py` — root-owned helper.
- `/Library/LaunchDaemons/local.awakintosh.watchdog.plist` — watchdog, checked every five seconds.

No wake session starts during installation. Ensure `/usr/local/bin` is on your `PATH`. Installation refuses to replace a helper with an active session or pending recovery; first run `awakintosh stop`. Keep other users from starting sessions while upgrading or removing the tool. Installation is not transactional; if it fails, do not start a session until rerunning it succeeds.

### Existing local installations

The public project intentionally retains the original `local.awakintosh` service identifier and system paths, so a second competing watchdog is not installed. The installer does not remove existing `~/.local/bin/awakintosh` launchers or shell aliases. Use `type -a awakintosh` to find overrides and `/usr/local/bin/awakintosh` to explicitly use the shared launcher.

## Usage

```sh
awakintosh           # Default: up to 120 minutes
awakintosh 30        # Up to 30 minutes
awakintosh status
awakintosh stop
awakintosh --help
```

Durations are whole numbers from 1 through 120, without leading zeros. Keep the initiating terminal open; Ctrl+C stops early. Closing it may send a hangup signal and end the session.

When a started run exits normally, is interrupted, or encounters a handled error, it reports its elapsed session duration:

```text
Wake time: 0h 12m 34s.
Awakintosh ended; normal sleep restored.
```

The restoration message is printed only if the cleanup path succeeds. Elapsed time is measured using a monotonic clock, from successful session start through cleanup, and may include a short watchdog/polling delay. It is not a hardware measurement of actual awake time. SIGKILL, a crash, power loss, or a terminal that can no longer display output can prevent a final message.

## Safety and recovery

- Sessions last at most 120 minutes unless stopped earlier. System sleep is restored on expiration, handled interruption, or detected owner/boot changes.
- The watchdog checks every five seconds when macOS schedules it. Recovery is not instantaneous and is not a hard real-time guarantee.
- The helper refuses to take ownership if another tool has already disabled sleep.
- Recovery state lives in `/var/db/local.awakintosh`, restricted to root. It is retained until restoration succeeds so the watchdog can retry.
- Process identity checks use a consistent locale to avoid false stops when the terminal and launchd use different languages.
- Do not have another utility change `disablesleep` during a session; Awakintosh cannot coordinate ownership with unrelated tools.
- Thermal protection, critical battery behavior, forced sleep, shutdowns, and hardware limitations are not overridden or guaranteed against.

Check the current setting with `pmset -g`; `SleepDisabled 0` means sleep is enabled. If recovery fails, try `awakintosh stop` and inspect the diagnostics. As a last resort, an administrator can restore sleep directly:

```sh
sudo pmset -a disablesleep 0
```

That last command changes a system-wide setting; use it only when you intend to enable sleep, including if another tool owns the override.

## Diagnostics

Foreground diagnostics appear on stderr with timestamps and stop reasons. Watchdog diagnostics are written to `/var/log/local.awakintosh.watchdog.log`.

An optional temporary capture window can persist both foreground and watchdog records in `/var/log/local.awakintosh.sessions.log` (root-only). To enable three days of capture:

```sh
sudo /usr/bin/python3 -I -c 'import os,time; from pathlib import Path; os.umask(0o077); root=Path("/var/db/local.awakintosh"); root.mkdir(mode=0o700,parents=True,exist_ok=True); (root/"diagnostics-until").write_text(str(time.time()+72*3600))'
```

Inspect captured records:

```sh
sudo cat /var/log/local.awakintosh.sessions.log
```

Persistent capture stops when the window expires; stderr/watchdog diagnostics continue. Existing records are preserved. Logs can contain process IDs and start timestamps; review them before sharing. This is local capture, not a notification or cloud monitoring service.

## Uninstall

From the checkout:

```sh
./scripts/uninstall.sh
```

Removal restores any owned session first. If that fails, it leaves the watchdog installed for recovery. It removes only the shared CLI, helper, and launchd plist. Logs, the state directory, historical per-user launchers, and shell aliases are preserved.

## Development

```sh
/usr/bin/python3 -m unittest discover -s tests -v
for script in bin/awakintosh scripts/*.sh; do /bin/sh -n "$script"; done
/usr/bin/plutil -lint launchd/local.awakintosh.watchdog.plist
```

Tests mock privileged power operations and do not require sudo. Real process-identity tests require macOS. CI runs these checks on macOS with Python 3.9 and Python 3.13. Installer/removal safety tests substitute all privileged commands in an isolated temporary checkout; actual system installation and real closed-lid behavior are not exercised by CI.

Project layout:

- `bin/awakintosh` — public CLI.
- `src/awakintosh/helper.py` — session controller and diagnostics.
- `launchd/` — watchdog configuration.
- `scripts/` — installation and removal.
- `tests/` — controller, duration, locale, diagnostics, and CLI tests.

## License

MIT. See [LICENSE](LICENSE).
