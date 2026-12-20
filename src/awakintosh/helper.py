#!/usr/bin/python3
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time
import uuid


ROOT = Path("/var/db/local.awakintosh")
SERVICE = "system/local.awakintosh.watchdog"
MONITOR_UNTIL = ROOT / "diagnostics-until"
SESSION_LOG = Path("/var/log/local.awakintosh.sessions.log")


def diagnostic(event, **details):
    record = json.dumps({
        "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "pid": os.getpid(),
        "event": event,
        **details,
    })
    try:
        if time.time() < float(MONITOR_UNTIL.read_text()):
            fd = os.open(str(SESSION_LOG),
                         os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
                         0o600)
            with os.fdopen(fd, "a") as stream:
                stream.write(record + "\n")
    except (OSError, ValueError):
        pass
    try:
        print("awakintosh: " + record, file=sys.stderr, flush=True)
    except OSError:
        pass


def command(*args):
    # Session identities must match even when launchd and the terminal use different languages.
    env = dict(os.environ, LC_ALL="C")
    return subprocess.check_output(args, text=True, timeout=15, env=env)


def boot_id():
    return command("/usr/sbin/sysctl", "-n", "kern.boottime").strip()


def owner_id(pid):
    try:
        return command("/bin/ps", "-p", str(pid), "-o", "lstart=").strip()
    except subprocess.CalledProcessError:
        return ""


def sleep_disabled():
    output = command("/usr/bin/pmset", "-g")
    match = re.search(r"^\s*(?:SleepDisabled|disablesleep)\s+([01])\s*$",
                      output, re.MULTILINE | re.IGNORECASE)
    return bool(match and match.group(1) == "1")


def set_sleep(disabled):
    subprocess.run(
        ["/usr/bin/pmset", "-a", "disablesleep", str(int(disabled))],
        check=True, timeout=15,
    )
    if sleep_disabled() != disabled:
        raise RuntimeError("Power setting did not match the requested state.")


class Controller:
    def __init__(self, root=ROOT):
        self.root = root
        self.state_file = root / "session.json"

    @contextlib.contextmanager
    def locked(self):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (self.root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def read(self):
        try:
            return json.loads(self.state_file.read_text())
        except FileNotFoundError:
            return None

    def write(self, state):
        temporary = self.root / "session.new"
        with temporary.open("w") as stream:
            json.dump(state, stream)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(self.state_file)

    def restore(self, reason="explicit stop", **details):
        # Keep recovery state until the system confirms sleep is enabled again.
        diagnostic("stopping", reason=reason, **details)
        set_sleep(False)
        self.state_file.unlink()
        diagnostic("sleep restored", reason=reason)

    def check(self):
        with self.locked():
            try:
                state = self.read()
                if state is None:
                    return
                current_boot = boot_id()
                now = time.time()
                ticks = time.monotonic()
                current_owner = owner_id(state["pid"])
                if state["boot"] != current_boot:
                    reason = "boot identity changed"
                    details = {"expected": state["boot"], "actual": current_boot}
                elif now >= state["deadline"]:
                    reason = "wall-clock deadline reached"
                    details = {"now": now, "deadline": state["deadline"]}
                elif ticks >= state["monotonic_deadline"]:
                    reason = "monotonic deadline reached"
                    details = {"now": ticks, "deadline": state["monotonic_deadline"]}
                elif current_owner != state["owner"]:
                    reason = "owner missing or identity changed"
                    details = {"owner_pid": state["pid"],
                               "expected": state["owner"], "actual": current_owner}
                else:
                    return
            except (ValueError, KeyError, TypeError) as error:
                reason = "invalid session state"
                details = {"error": str(error)}
            self.restore(reason, **details)

    def start(self, seconds):
        command("/bin/launchctl", "print", SERVICE)
        with self.locked():
            if self.read() is not None:
                raise RuntimeError("A session or pending recovery already exists. Use awakintosh stop.")
            if sleep_disabled():
                raise RuntimeError("Sleep is already disabled by another tool; refusing to take ownership.")
            token = uuid.uuid4().hex
            self.write({
                "token": token,
                "boot": boot_id(),
                "pid": os.getpid(),
                "owner": owner_id(os.getpid()),
                "deadline": time.time() + seconds,
                "monotonic_deadline": time.monotonic() + seconds,
            })
            try:
                set_sleep(True)
            except BaseException:
                self.restore("failed to enable sleep override")
                raise
            diagnostic("session started", duration_seconds=seconds)
            return token

    def stop(self, token=None, reason="explicit stop"):
        with self.locked():
            state = self.read()
            if state is not None and (token is None or state["token"] == token):
                self.restore(reason)

    def active(self, token):
        with self.locked():
            state = self.read()
            return state is not None and state["token"] == token

    def status(self):
        with self.locked():
            state = self.read()
            if state is None:
                print("No awakintosh session. System sleep disabled:", sleep_disabled())
            else:
                remaining = max(0, min(
                    state["deadline"] - time.time(),
                    state["monotonic_deadline"] - time.monotonic(),
                ))
                print("Awakintosh active or awaiting recovery; {:.0f} seconds remaining.".format(remaining))


def interrupted(signum, frame):
    diagnostic("signal received", signal=signal.Signals(signum).name)
    raise KeyboardInterrupt


def format_duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return "{}h {:02d}m {:02d}s".format(hours, minutes, seconds)


def main():
    if os.geteuid() != 0:
        raise RuntimeError("Run through awakintosh (administrator access is required).")
    os.umask(0o077)
    controller = Controller()
    action = sys.argv[1] if len(sys.argv) > 1 else "run"
    if action == "check":
        controller.check()
    elif action == "stop":
        controller.stop()
        print("Awakintosh stopped; normal sleep restored.")
    elif action == "status":
        controller.status()
    elif action == "run":
        minutes = int(sys.argv[2]) if len(sys.argv) > 2 else 120
        if not 1 <= minutes <= 120:
            raise ValueError("Duration must be between 1 and 120 minutes.")
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, interrupted)
        token = None
        started = None
        try:
            token = controller.start(minutes * 60)
            started = time.monotonic()
            print("Awakintosh: awake with lid closed for up to {} minutes.".format(minutes), flush=True)
            print("Ctrl+C stops early. Keep the laptop ventilated; do not put it in a bag.", flush=True)
            while controller.active(token):
                controller.check()
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                if token is not None:
                    controller.stop(token, reason="run process cleanup")
            finally:
                if started is not None:
                    elapsed = max(0, time.monotonic() - started)
                    print("Wake time: {}.".format(format_duration(elapsed)), flush=True)
                    diagnostic("run ended", elapsed_seconds=round(elapsed, 3))
                else:
                    print("Wake time: 0h 00m 00s (session did not start).", flush=True)
        print("Awakintosh ended; normal sleep restored.")
    else:
        raise ValueError("Unknown action.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        diagnostic("error", error=str(error))
        print("awakintosh: {}".format(error), file=sys.stderr)
        sys.exit(1)
