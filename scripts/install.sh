#!/bin/sh
set -eu

if [ "$(/usr/bin/uname -s)" != Darwin ]; then
    printf '%s\n' 'Awakintosh supports macOS only.' >&2
    exit 1
fi
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ ! -x /usr/bin/python3 ] ||
   ! /usr/bin/python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    printf '%s\n' 'Python 3.9+ at /usr/bin/python3 is required. Install Apple Command Line Tools: xcode-select --install' >&2
    exit 1
fi
for file in bin/awakintosh src/awakintosh/helper.py launchd/local.awakintosh.watchdog.plist; do
    [ -f "$project/$file" ] || { printf 'Missing project file: %s\n' "$file" >&2; exit 1; }
done
/usr/bin/plutil -lint "$project/launchd/local.awakintosh.watchdog.plist"
if [ "$(/usr/bin/id -u)" -ne 0 ]; then
    exec /usr/bin/sudo /bin/sh "$project/scripts/install.sh"
fi

destination=/Library/PrivilegedHelperTools/local.awakintosh
plist=/Library/LaunchDaemons/local.awakintosh.watchdog.plist
service=system/local.awakintosh.watchdog
if [ -e /var/db/local.awakintosh/session.json ]; then
    printf '%s\n' 'Stop the current session or finish pending recovery before installing: awakintosh stop' >&2
    exit 1
fi
if /bin/launchctl print "$service" >/dev/null 2>&1; then
    /bin/launchctl bootout "$service"
fi
/usr/bin/install -d -o root -g wheel -m 755 "$destination" /usr/local/bin
/usr/bin/install -o root -g wheel -m 644 "$project/src/awakintosh/helper.py" "$destination/helper.py"
/usr/bin/install -o root -g wheel -m 644 "$project/launchd/local.awakintosh.watchdog.plist" "$plist"
/usr/bin/install -o root -g wheel -m 755 "$project/bin/awakintosh" /usr/local/bin/awakintosh
/bin/launchctl bootstrap system "$plist"
/bin/launchctl print "$service" >/dev/null
printf '%s\n' 'Installed /usr/local/bin/awakintosh. No keep-awake session was started.' \
    'Ensure /usr/local/bin is on PATH. Existing aliases or other awakintosh launchers may take precedence.'
