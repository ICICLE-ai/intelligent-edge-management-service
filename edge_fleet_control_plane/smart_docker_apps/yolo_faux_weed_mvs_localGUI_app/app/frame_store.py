"""Thread-safe latest-frame store (raw + processed per camera)."""

import threading
import time


class FrameStore(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.raw_frames = {}
        self.processed_frames = {}
        self.last_inference = {}
        self.status = {}
        self.raw_seq = {}
        self.received_at = {}

    def update_raw(self, camera_id, raw_frame, fallback_processed_frame, status_updates):
        with self.lock:
            self.raw_seq[camera_id] = self.raw_seq.get(camera_id, 0) + 1
            self.raw_frames[camera_id] = raw_frame.copy()
            self.received_at[camera_id] = time.monotonic()
            if camera_id not in self.processed_frames:
                self.processed_frames[camera_id] = fallback_processed_frame.copy()
            status = self.status.setdefault(camera_id, {})
            status.update(status_updates)

    def update_processed(self, camera_id, processed_frame, status_updates, inferred=False):
        with self.lock:
            self.processed_frames[camera_id] = processed_frame.copy()
            if inferred:
                self.last_inference[camera_id] = (time.monotonic(), self.processed_frames[camera_id])
            status = self.status.setdefault(camera_id, {})
            status.update(status_updates)

    def raw_generation(self, camera_id):
        with self.lock:
            return self.raw_seq.get(camera_id, 0)

    def fresh_camera_ids(self):
        with self.lock:
            now = time.monotonic()
            return sorted(i for i, at in self.received_at.items() if now - at < 5)

    def preview_frame(self, camera_id, processed=False):
        with self.lock:
            if processed:
                result = self.last_inference.get(camera_id)
                if result is not None and time.monotonic() - result[0] < 5:
                    return result[1]
                return None
            at = self.received_at.get(camera_id)
            if at is not None and time.monotonic() - at < 5:
                # update_raw replaces this private copy, so encoding can run outside the lock.
                return self.raw_frames[camera_id]

    def camera_ids(self):
        with self.lock:
            return sorted(set(self.raw_frames.keys()) | set(self.processed_frames.keys()))

    def get_status(self, camera_id):
        with self.lock:
            return dict(self.status.get(camera_id, {}))

    def get(self, camera_id, stream_type):
        with self.lock:
            frames = self.raw_frames if stream_type == "raw" else self.processed_frames
            frame = frames.get(camera_id)
            if frame is None:
                return None
            return frame.copy()
