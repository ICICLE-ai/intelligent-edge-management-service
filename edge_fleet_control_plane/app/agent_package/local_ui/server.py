"""Loopback dashboard for the IEMS Jetson agent (Python 3.6+)."""

import json
import os
import re
import socket
import subprocess
import time
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlsplit

BASE = Path(os.getenv("ICICLE_BASE_DIR", "/opt/icicle-edge"))
STATIC = Path(__file__).resolve().parent / "static"
MVS_PREVIEW_PORT = 8766
ID = r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}"
FILES = {"index.html": "text/html", "app.js": "text/javascript", "app.css": "text/css",
         "portal.css": "text/css",
         "pico.min.css": "text/css", "PICO-LICENSE.txt": "text/plain"}


def preview_data(path, mime, limit, capabilities=None):
    connection = HTTPConnection("127.0.0.1", MVS_PREVIEW_PORT, timeout=1.5)
    try:
        connection.request("GET", path, headers={"X-IEMS-Preview": "1"})
        response = connection.getresponse()
        if response.status == 200 and response.getheader("Content-Type") == mime:
            data = response.read(limit + 1)
            if len(data) <= limit:
                if capabilities is not None:
                    capabilities["processed"] = response.getheader("X-IEMS-Processed-Preview") == "1"
                return data
    except (OSError, HTTPException):
        pass
    finally:
        connection.close()


def local_cameras():
    capabilities = {}
    data = preview_data("/cameras", "application/json", 4096, capabilities)
    try:
        ids = json.loads((data or b"[]").decode("ascii"))
    except ValueError:
        return []
    if not isinstance(ids, list):
        return []
    cameras = []
    for i in ids:
        if type(i) is not int or not 0 <= i <= 99999:
            continue
        camera = {"label": "Camera %d · Local input" % i, "url": "/api/cameras/%d.jpg" % i}
        if capabilities.get("processed"):
            camera["processed_url"] = "/api/cameras/%d/processed.jpg" % i
        cameras.append(camera)
    return cameras


def read_json(path):
    try:
        with path.open(encoding="utf-8") as stream:
            value = json.load(stream)
        return value if isinstance(value, dict) else {}
    except (ValueError, OSError):
        return {}


def command(args):
    """Return success and displayable output, even on a host without systemd or Docker."""
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                timeout=5, stdin=subprocess.DEVNULL)
        return result.returncode == 0, result.stdout[-65536:].decode("utf-8", "replace").strip()
    except FileNotFoundError:
        return False, "%s is not installed." % args[0]
    except (OSError, subprocess.TimeoutExpired):
        return False, "%s is unavailable." % args[0]


def settings():
    return read_json(BASE / "config" / "device_config.json")


def heartbeat(cfg):
    data = read_json(BASE / "state" / "last_heartbeat.json")
    return data if cfg.get("device_id") and cfg["device_id"] == data.get("device_id") else {}


def containers():
    ok, output = command(["docker", "ps", "-a", "--no-trunc", "--format",
                          "{{.ID}}\t{{.Names}}\t{{.State}}"])
    rows = {}
    if ok:
        for line in output.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                rows[parts[0]] = {"name": parts[1], "state": parts[2]}
    return ok, rows


def deployment_rows(hb, docker_ok, actual):
    portal = {r["deployment_uid"]: r for r in hb.get("deployments", []) if r.get("deployment_uid")}
    directory = BASE / "deployments"
    folders = {p.name: p for p in directory.glob("*") if p.is_dir() and not p.is_symlink()}
    rows = []
    for uid in sorted(set(portal) | set(folders)):
        if not re.fullmatch(ID, uid):
            continue
        folder = folders.get(uid)
        state = read_json(folder / "state.json") if folder else {}
        payload = read_json(folder / "deploy_payload.json") if folder else {}
        spec = payload.get("container") or {}
        record = portal.get(uid, {})
        container_id = state.get("container_id", "")
        observed = actual.get(container_id, {})
        name = state.get("container_name") or spec.get("container_name")
        status = record.get("status")
        actions = []
        if record.get("local_control"):
            if status == "STOPPED":
                actions = ["restart"]
            elif status in ("RUNNING", "DEGRADED", "STARTING", "DELIVERING", "DOWNLOADING", "PULLING"):
                actions = ["stop"]
        rows.append({
            "id": uid, "title": (payload.get("model") or {}).get("display_name") or name or uid,
            "name": name, "image": state.get("image") or spec.get("image"), "portal": status,
            "desired": state.get("desired"), "observed": observed.get("state") or (
                "unavailable" if not docker_ok else "absent" if container_id else "unconfirmed"),
            "logs": bool(observed), "actions": actions,
            "cameras": [],  # Older dashboard tabs iterate this field on each refresh.
        })
    return rows


def snapshot():
    cfg = settings()
    hb = heartbeat(cfg)
    docker_ok, actual = containers()
    ok, service = command(["systemctl", "is-active", "icicle-edge-agent"])
    interval = int((cfg.get("heartbeat") or {}).get("interval_seconds") or 30)
    at = hb.get("at")
    return {
        "device": cfg.get("device_name") or socket.gethostname(), "hostname": socket.gethostname(),
        "device_id": cfg.get("device_id"), "version": hb.get("version"),
        "agent": "active" if ok else (service if service in ("inactive", "failed", "activating") else "unavailable"),
        "docker": docker_ok, "heartbeat": at, "recent": bool(at and time.time() - at < 3 * interval),
        "platform": hb.get("platform") or {},
        "local_cameras": local_cameras(),
        "deployments": deployment_rows(hb, docker_ok, actual),
    }


def redact(text):
    # Agent launch lines can contain arbitrary model-defined secret environment variables.
    text = re.sub(r"(?m)^.*\brunning: docker run\b.*$", "[container launch arguments hidden]", text)
    text = re.sub(r"(?i)\b(?:https?|rtsps?)://\S+", "[URL hidden]", text)
    text = re.sub(r"(?i)\bBearer\s+\S+|\bdkey_[\w-]+", "[credential hidden]", text)
    return re.sub(r"(?i)([\w-]*(?:token|password|secret|api[_-]?key)[\w-]*[\x22\x27]?\s*[:=]\s*)[^\s,]+",
                  r"\1[redacted]", text)


def log_tail(uid):
    if uid == "agent":
        args = ["journalctl", "-u", "icicle-edge-agent", "-n", "100", "--no-pager", "-o", "short-iso"]
    else:
        if not re.fullmatch(ID, uid):
            return 404, "Unknown deployment."
        directory = BASE / "deployments" / uid
        if directory.is_symlink():
            return 404, "Unknown deployment."
        state = read_json(directory / "state.json")
        cid = state.get("container_id") or ""
        if not re.fullmatch(r"[a-f0-9]{12,64}", cid):
            return 404, "No recorded container logs for this deployment."
        args = ["docker", "logs", "--tail", "100", "--timestamps", cid]
    ok, output = command(args)
    return (200 if ok else 503), redact(output)


def submit(uid, action):
    import requests  # Already shipped with the agent.

    cfg = settings()
    key = read_json(BASE / "config" / "device_credentials.json").get("api_key")
    device = cfg.get("device_id")
    if not key or not device or not re.fullmatch(ID, device):
        return 409, "Enroll this device before sending commands."
    if not any(r.get("deployment_uid") == uid and r.get("local_control")
               for r in heartbeat(cfg).get("deployments", [])):
        return 403, "Only deployments targeting this device alone can be controlled here."
    url = cfg["portal"]["base_url"].rstrip("/") + "/api/agent/devices/%s/deployments/%s/%s" % (device, uid, action)
    try:
        response = requests.post(url, headers={"Authorization": "Bearer " + key,
                                 "ngrok-skip-browser-warning": "1"}, timeout=10, allow_redirects=False)
    except requests.RequestException:
        return 503, "No response from the control plane. Refresh the deployment before retrying."
    if response.status_code == 202:
        return 202, "Command submitted. The deployment will update after the agent acknowledges it."
    if response.status_code == 409:
        return 409, "The deployment changed state. Refresh before retrying."
    return 502, "The control plane did not accept the command (HTTP %d)." % response.status_code


class Handler(BaseHTTPRequestHandler):
    def reply(self, status, content, mime="application/json"):
        if mime == "application/json":
            content = json.dumps(content).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime if mime == "image/jpeg" else mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(content)

    def valid_host(self):
        host = self.headers.get("Host", "")
        return bool(re.fullmatch(r"(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?", host))

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {"message": "Local connections only."})
        url = urlsplit(self.path)
        if url.path == "/api/status":
            return self.reply(200, snapshot())
        camera = re.fullmatch(r"/api(/cameras/[0-9]{1,5}(?:/processed)?\.jpg)", url.path)
        if camera:
            data = preview_data(camera.group(1), "image/jpeg", 1024 * 1024)
            if data and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
                return self.reply(200, data, "image/jpeg")
            return self.reply(503, {"message": "Waiting for a fresh camera frame."})
        if url.path == "/api/logs":
            status, output = log_tail(parse_qs(url.query).get("source", ["agent"])[0])
            return self.reply(status, {"message": output})
        name = "index.html" if url.path == "/" else url.path[1:]
        if name in FILES:
            return self.reply(200, (STATIC / name).read_bytes(), FILES[name])
        self.reply(404, {"message": "Page not found."})

    def log_request(self, code="-", size="-"):
        if not getattr(self, "path", "").startswith("/api/cameras/"):
            super().log_request(code, size)

    def do_POST(self):
        # Browsers must issue a same-origin request from our own dashboard.
        if (not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers.get("Host", "")
                or self.headers.get("X-IEMS-Action") != "1"):
            return self.reply(403, {"message": "Open the dashboard to send commands."})
        match = re.fullmatch(r"/api/deployments/(%s)/(stop|restart)" % ID, self.path)
        if not match:
            return self.reply(404, {"message": "Unknown action."})
        status, message = submit(*match.groups())
        self.reply(status, {"message": message})


class LocalServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    port = int(os.getenv("ICICLE_UI_PORT", "8765"))
    with LocalServer(("127.0.0.1", port), Handler) as server:
        print("IEMS device console: http://127.0.0.1:%d" % server.server_port, flush=True)
        server.serve_forever()
