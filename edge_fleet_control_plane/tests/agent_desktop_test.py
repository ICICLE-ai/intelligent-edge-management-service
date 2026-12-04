"""Test deployment restart and desktop presentation without a graphical login."""
import configparser
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.agent_package.agent import main as agent
from app.agent_package.local_ui import desktop


class DesktopTest(unittest.TestCase):
    def test_restart_event(self):
        for operation, running, launcher_works in [
                ("restart_deployment", True, True), ("restart_deployment", False, True),
                ("restart_deployment", True, False), ("deploy_model", True, True)]:
            with self.subTest(operation=operation, running=running, launcher=launcher_works), ExitStack() as stack:
                base = Path(stack.enter_context(tempfile.TemporaryDirectory()))
                stack.enter_context(patch.object(agent, "DEPLOYMENTS_DIR", base))
                model = base / "camera/model/weights"
                model.parent.mkdir(parents=True)
                model.write_bytes(b"cached")
                for name in ("ensure_image", "validate_bind_mounts", "collect_provenance"):
                    stack.enter_context(patch.object(agent, name, return_value={}))
                stack.enter_context(patch.object(agent, "_run_container", return_value="cid",
                                                 side_effect=None if running else RuntimeError("exited")))
                ack = stack.enter_context(patch.object(agent, "send_ack"))
                def launch(*args, **kwargs):
                    self.assertEqual(agent.load_json(base / "camera/state.json")["container_id"], "cid")
                    if not launcher_works:
                        raise subprocess.CalledProcessError(1, args[0])
                systemctl = stack.enter_context(patch.object(agent.subprocess, "run", side_effect=launch))
                payload = {"deployment_uid": "camera", "container": {"image": "test", "container_name": "cam"},
                           "artifact": {"filename": "weights"}}
                agent._start_container_from_payload({}, payload, request_id="req", operation=operation,
                                                    skip_download=True)
                if operation == "restart_deployment" and running:
                    self.assertEqual(systemctl.call_args[0][0],
                                     ["systemctl", "--no-block", "start", "icicle-edge-show-ui.service"])
                else:
                    systemctl.assert_not_called()
                self.assertEqual(ack.call_args[1]["status"], "RUNNING" if running else "FAILED")

    def test_only_active_local_desktop_receives_request(self):
        session = dict(User="1000", Active="yes", Remote="no", Class="user", Type="x11")
        for override, eligible in [({}, True), ({"Type": "wayland"}, True), ({"Remote": "yes"}, False),
                                   ({"Class": "greeter"}, False), ({"Type": "tty"}, False),
                                   ({"Active": "no"}, False), ({"User": "0"}, False)]:
            with self.subTest(override=override), ExitStack() as stack:
                stack.enter_context(patch.object(desktop, "login_properties", side_effect=[
                    {"ActiveSession": "c3"}, dict(session, **override)]))
                user = SimpleNamespace(pw_name="nvidia", pw_uid=1000)
                stack.enter_context(patch.object(desktop.pwd, "getpwuid", return_value=user))
                ready = stack.enter_context(patch.object(desktop, "wait_for_dashboard"))
                call = stack.enter_context(patch.object(desktop.subprocess, "run"))
                desktop.dispatch()
                if eligible:
                    ready.assert_called_once()
                    args = call.call_args[0][0]
                    self.assertEqual(args[:4], ["runuser", "-u", "nvidia", "--"])
                    self.assertIn("DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus", args)
                    self.assertEqual(args[-2:], ["reload-or-restart", desktop.BROWSER_UNIT])
                else:
                    ready.assert_not_called()
                    call.assert_not_called()
        with patch.object(desktop, "login_properties", return_value={}):
            self.assertIsNone(desktop.active_desktop_user())

    def test_open_or_reuse_window(self):
        with tempfile.TemporaryDirectory() as data, ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {"XDG_DATA_HOME": data, "DISPLAY": ":0"}))
            stack.enter_context(patch.object(desktop.os, "geteuid", return_value=1000))
            stack.enter_context(patch.object(desktop.shutil, "which", side_effect=lambda name: "/bin/" + name))
            focus = stack.enter_context(patch.object(desktop.subprocess, "run"))
            launch = stack.enter_context(patch.object(desktop.os, "execv"))
            focus.return_value = Mock(returncode=0)
            desktop.open_window()
            launch.assert_not_called()
            focus.return_value = Mock(returncode=1)
            # execv replaces the helper with the browser process.
            launch.side_effect = SystemExit()
            with self.assertRaises(SystemExit):
                desktop.open_window()
            self.assertIn("--app=" + desktop.URL, launch.call_args[0][1])

    def test_running_desktop_manager_on_install_and_uninstall(self):
        user = SimpleNamespace(pw_uid=1000, pw_name="nvidia")
        with patch.object(Path, "glob", return_value=[Path("/run/user/1000/bus")]), \
                patch.object(Path, "is_socket", return_value=True), \
                patch.object(desktop.pwd, "getpwuid", return_value=user), \
                patch.object(desktop, "user_systemctl") as manager:
            desktop.update_managers()
            manager.assert_called_once_with(user, "daemon-reload")
            manager.reset_mock()
            desktop.update_managers(uninstall=True)
            self.assertEqual(manager.call_args_list, [call(user, "stop", desktop.BROWSER_UNIT),
                                                     call(user, "daemon-reload")])

    def test_unit_wiring(self):
        units = ROOT / "app/agent_package/systemd"
        def unit(name):
            config = configparser.ConfigParser()
            self.assertTrue(config.read(str(units / name)))
            return config
        wants = unit("icicle-edge-agent.service")["Unit"]["Wants"].split()
        self.assertIn("icicle-edge-ui.service", wants)
        self.assertIn("icicle-edge-show-ui.service", wants)
        show = unit("icicle-edge-show-ui.service")["Unit"]
        for key in ("Wants", "After"):
            self.assertIn("icicle-edge-ui.service", show[key].split())
        browser = unit(desktop.BROWSER_UNIT)["Service"]
        self.assertTrue(browser["ExecStart"].endswith("desktop.py open"))
        self.assertTrue(browser["ExecReload"].endswith("desktop.py focus"))


if __name__ == "__main__":
    unittest.main()
