"""Encode the most recent MVS frame on request for the device console."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2


class PreviewHandler(BaseHTTPRequestHandler):
    timeout = 2

    def do_GET(self):
        if self.headers.get("X-IEMS-Preview") != "1":
            self.send_error(403)
            return
        store = self.server.frame_store
        if self.path == "/cameras":
            data = json.dumps(store.fresh_camera_ids()).encode("ascii")
            mime = "application/json"
        else:
            match = re.fullmatch(r"/cameras/([0-9]{1,5})(/processed)?\.jpg", self.path)
            frame = store.preview_frame(int(match.group(1)), processed=bool(match.group(2))) if match else None
            if frame is None:
                self.send_error(404)
                return
            height, width = frame.shape[:2]
            if max(height, width) > 800:
                ratio = 800.0 / max(height, width)
                size = (max(1, int(width * ratio)), max(1, int(height * ratio)))
                frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
            ok, encoded = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
            if not ok:
                self.send_error(503)
                return
            data, mime = encoded.tobytes(), "image/jpeg"
        self.send_response(200)
        if self.path == "/cameras":
            self.send_header("X-IEMS-Processed-Preview", "1")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_request(self, *args):
        # Keep per-frame requests out of the inference log.
        pass


def start_preview(store, port=8766):
    try:
        server = HTTPServer(("127.0.0.1", port), PreviewHandler)
    except OSError as exc:
        print("Local camera preview unavailable: %s" % exc)
        return None
    server.frame_store = store
    threading.Thread(target=server.serve_forever, name="local-preview", daemon=True).start()
    return server
