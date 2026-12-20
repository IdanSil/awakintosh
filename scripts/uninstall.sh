#!/bin/sh
set -eu

if [ "$(/usr/bin/uname -s)" != Darwin ]; then
    printf '%s\n' 'Awakintosh supports macOS only.' >&2
    exit 1
fi
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$(/usr/bin/id -u)" -ne 0 ]; then
    exec /usr/bin/sudo /bin/sh "$project/scripts/uninstall.sh"
fi

helper=/Library/PrivilegedHelperTools/local.awakintosh/helper.py
state=/var/db/local.awakintosh/session.json
service=system/local.awakintosh.watchdog
if [ -e "$state" ]; then
    if [ ! -f "$helper" ]; then
        printf '%s\n' 'Cannot restore an owned session: helper is missing. Recover it before uninstalling.' >&2
        exit 1
    fi
    /usr/bin/python3 -I "$helper" stop
    [ ! -e "$state" ] || { printf '%s\n' 'Recovery is still pending; leaving watchdog installed.' >&2; exit 1; }
fi
if /bin/launchctl print "$service" >/dev/null 2>&1; then
    /bin/launchctl bootout "$service"
fi
/bin/rm -f /Library/LaunchDaemons/local.awakintosh.watchdog.plist "$helper" /usr/local/bin/awakintosh
printf '%s\n' 'Removed shared Awakintosh installation. Logs and state directory were preserved.' \
    'Legacy per-user launchers and shell aliases were not modified.'
