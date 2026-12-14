"""Заглушка сервиса по схеме API жюри — чтобы проверить сам тестер и показать эталон ответа.
  python scripts/mock_jury_server.py --port 8077 --key SECRET [--bad]
--bad: намеренно ломает ответ (нет ключевой проверки, PNG вместо JPEG, таймкод вне видео) — тестер должен это поймать."""
import argparse
import base64
import json
import tempfile
import threading
import time
import uuid
from email.parser import BytesParser
from email.policy import default
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2

JOBS: dict[str, dict] = {}


def process(job_id: str, path: Path, bad: bool):
    time.sleep(2)  # имитация обработки
    cap = cv2.VideoCapture(str(path))
    dur = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 30)
    cap.set(cv2.CAP_PROP_POS_MSEC, 1000)
    ok, frame = cap.read()
    cap.release()
    ext = ".png" if bad else ".jpg"
    img = base64.b64encode(cv2.imencode(ext, frame)[1].tobytes()).decode()
    JOBS[job_id] = {"job_id": job_id, "status": "done", "verdict": "violation", "violations": [{
        "type": "Посторонний в кассе", "timecode_sec": dur + 50 if bad else 1.0,
        "description": "Во время обслуживания в кассу заходит второй посетитель.",
        "evidence_frames": [{"timestamp_sec": 1.0, "image_base64": img}]}]}


class H(BaseHTTPRequestHandler):
    key, bad = "", False

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        return self.bad or self.headers.get("X-API-Key") == self.key

    def do_POST(self):
        if self.path != "/api/v1/analyze":
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        if not self._auth():
            return self._send(401, {"error": "invalid api key"})
        msg = BytesParser(policy=default).parsebytes(
            f"Content-Type: {self.headers['Content-Type']}\r\n\r\n".encode() + body)
        part = next((p for p in msg.iter_parts() if p.get_param("name", header="content-disposition") == "file"), None)
        if part is None:
            return self._send(400, {"error": "field 'file' required"})
        tmp = Path(tempfile.mkdtemp()) / "video.mov"
        tmp.write_bytes(part.get_payload(decode=True))
        job_id = uuid.uuid4().hex[:8]
        JOBS[job_id] = {"job_id": job_id, "status": "processing"}
        threading.Thread(target=process, args=(job_id, tmp, self.bad), daemon=True).start()
        self._send(202, {"job_id": job_id})

    def do_GET(self):
        if not self.path.startswith("/api/v1/jobs/"):
            return self._send(404, {"error": "not found"})
        if not self._auth():
            return self._send(401, {"error": "invalid api key"})
        job = JOBS.get(self.path.rsplit("/", 1)[-1])
        return self._send(200, job) if job else self._send(404, {"error": "job not found"})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8077)
    ap.add_argument("--key", default="SECRET")
    ap.add_argument("--bad", action="store_true")
    a = ap.parse_args()
    H.key, H.bad = a.key, a.bad
    ThreadingHTTPServer(("127.0.0.1", a.port), H).serve_forever()
