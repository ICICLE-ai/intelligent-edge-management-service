"""Present the loopback console in the Jetson's active desktop (Python 3.6+)."""

import os
import pwd
import shutil
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path


URL = "http://127.0.0.1:8765/"
BROWSER_UNIT = "icicle-edge-browser.service"


def login_properties(kind, identifier, *names):
    args = ["loginctl", "show-" + kind, identifier]
    for name in names:
        args.extend(["-p", name])
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            universal_newlines=True, timeout=3)
    if result.returncode:
        return {}
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


def active_desktop_user():
    seat = login_properties("seat", "seat0", "ActiveSession")
    if not seat.get("ActiveSession"):
        return None
    session = login_properties("session", seat["ActiveSession"], "Active", "Remote",
                               "Class", "Type", "User")
    if (session.get("Active") == "yes" and session.get("Remote") == "no"
            and session.get("Class") == "user" and session.get("Type") in ("x11", "wayland")
            and session.get("User", "").isdigit() and int(session["User"]) > 0):
        return pwd.getpwuid(int(session["User"]))
    return None


def wait_for_dashboard():
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        connection = HTTPConnection("127.0.0.1", 8765, timeout=0.5)
        try:
            connection.request("GET", "/")
            if connection.getresponse().status == 200:
                return
        except (OSError, HTTPException):
            pass
        finally:
            connection.close()
        time.sleep(0.2)
    raise RuntimeError("Local dashboard did not become available on port 8765.")


def user_systemctl(user, *args):
    runtime = "/run/user/%d" % user.pw_uid
    # The user's service manager supplies DISPLAY, XAUTHORITY and the desktop bus.
    subprocess.run(["runuser", "-u", user.pw_name, "--", "env", "XDG_RUNTIME_DIR=" + runtime,
                    "DBUS_SESSION_BUS_ADDRESS=unix:path=" + runtime + "/bus",
                    "systemctl", "--user", *args], check=True, timeout=5)


def dispatch():
    user = active_desktop_user()
    if user is None:
        print("No active local graphical user on seat0.")
        return
    wait_for_dashboard()
    user_systemctl(user, "--no-block", "reload-or-restart", BROWSER_UNIT)


def update_managers(uninstall=False):
    for bus in Path("/run/user").glob("[0-9]*/bus"):
        if not bus.parent.name.isdigit() or not (bus.parent / "systemd/private").is_socket():
            continue
        try:
            user = pwd.getpwuid(int(bus.parent.name))
            try:
                if uninstall:
                    user_systemctl(user, "stop", BROWSER_UNIT)
            finally:
                user_systemctl(user, "daemon-reload")
        except (KeyError, OSError, subprocess.SubprocessError) as error:
            print("Could not update desktop manager for %s: %s" % (bus.parent.name, error),
                  file=sys.stderr)


def focus_existing():
    if os.environ.get("DISPLAY") and shutil.which("wmctrl"):
        return subprocess.run(["wmctrl", "-a", "Device console · IEMS"],
                              timeout=3).returncode == 0
    return False


def open_window():
    if os.geteuid() == 0:
        raise RuntimeError("The dashboard browser must run as the desktop user.")
    if focus_existing():
        return
    for name in ("chromium-browser", "chromium", "google-chrome", "firefox"):
        executable = shutil.which(name)
        if not executable:
            continue
        family = "chromium" if name == "chromium-browser" else name
        if (Path("/snap") / family / "current").exists():
            data_dir = Path.home() / "snap" / family / "common"
        else:
            data_dir = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share")
        profile = data_dir / "iems-device-console" / family
        profile.mkdir(parents=True, exist_ok=True, mode=0o700)
        if name == "firefox":
            args = ["--no-remote", "--profile", str(profile), "--new-window", URL]
        else:
            args = ["--user-data-dir=" + str(profile), "--no-first-run",
                    "--no-default-browser-check", "--disable-background-mode", "--app=" + URL]
        # Keep the browser as the main process of the per-user singleton unit.
        os.execv(executable, [executable] + args)
    raise RuntimeError("No Chromium, Chrome or Firefox browser found on this desktop.")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["open"]:
            open_window()
        elif sys.argv[1:] == ["focus"]:
            focus_existing()
        elif sys.argv[1:] in (["installed"], ["uninstalled"]):
            update_managers(uninstall=sys.argv[1] == "uninstalled")
        elif not sys.argv[1:]:
            dispatch()
        else:
            sys.exit("Unknown desktop action.")
    except (OSError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
