"""
Minimal MJPEG web server (Python standard library + OpenCV only).

Lets you watch what the camera sees, with the YOLO boxes drawn, from any web
browser - no ROS, no rqt, no X display needed on the Jetson.

    http://<host>:<port>/              page with the live video
    http://<host>:<port>/stream        raw MJPEG stream
    http://<host>:<port>/snapshot.jpg  last frame as a JPEG

Frames are only JPEG-encoded while at least one browser is connected.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

_PAGE = b"""<!doctype html>
<html><head><meta charset="utf-8"><title>GeiCar - YOLO</title>
<style>body{margin:0;background:#111;color:#eee;font-family:sans-serif;text-align:center}
img{max-width:100%;height:auto;margin-top:8px}</style></head>
<body><h3>GeiCar camera + YOLO detections</h3><img src="/stream"></body></html>"""


class MjpegServer:

    def __init__(self, port: int, host: str = '0.0.0.0', jpeg_quality: int = 70):
        self.jpeg_quality = jpeg_quality
        self._jpeg = None
        self._frame_id = 0
        self._cond = threading.Condition()
        self._clients = 0
        self._last_encode = 0.0
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # keep the ROS console clean
                pass

            def do_GET(self):
                if self.path in ('/', '/index.html'):
                    self._send(200, 'text/html', _PAGE)
                elif self.path.startswith('/snapshot'):
                    jpeg = server._wait_frame(-1, timeout=2.0)[1]
                    if jpeg is None:
                        self._send(503, 'text/plain', b'No image received yet')
                    else:
                        self._send(200, 'image/jpeg', jpeg)
                elif self.path.startswith('/stream'):
                    self._stream()
                else:
                    self._send(404, 'text/plain', b'Not found')

            def _send(self, code, ctype, body):
                self.send_response(code)
                self.send_header('Content-Type', ctype)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _stream(self):
                self.send_response(200)
                self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=frame')
                self.send_header('Cache-Control', 'no-cache')
                self.end_headers()
                with server._cond:
                    server._clients += 1
                last_id = -1
                try:
                    while True:
                        last_id, jpeg = server._wait_frame(last_id, timeout=5.0)
                        if jpeg is None:
                            continue
                        self.wfile.write(b'--frame\r\nContent-Type: image/jpeg\r\n'
                                         + f'Content-Length: {len(jpeg)}\r\n\r\n'.encode()
                                         + jpeg + b'\r\n')
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass  # browser closed
                finally:
                    with server._cond:
                        server._clients -= 1

        self._httpd = ThreadingHTTPServer((host, port), Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    @property
    def has_clients(self) -> bool:
        return self._clients > 0

    def _wait_frame(self, last_id, timeout):
        """Block until a frame newer than last_id is available."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._frame_id == last_id or self._jpeg is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return last_id, None
                self._cond.wait(remaining)
            return self._frame_id, self._jpeg

    def publish(self, image: np.ndarray, is_rgb: bool = False):
        """Give a new frame (HxWx3 uint8). Cheap if nobody is watching."""
        now = time.monotonic()
        # Nobody watching: only refresh once per second (for /snapshot.jpg)
        if not self.has_clients and now - self._last_encode < 1.0:
            return
        self._last_encode = now
        bgr = cv2.cvtColor(image, cv2.COLOR_RGB2BGR) if is_rgb else image
        ok, buf = cv2.imencode('.jpg', bgr, [cv2.IMWRITE_JPEG_QUALITY, self.jpeg_quality])
        if not ok:
            return
        with self._cond:
            self._jpeg = buf.tobytes()
            self._frame_id += 1
            self._cond.notify_all()

    def close(self):
        self._httpd.shutdown()
        self._httpd.server_close()
