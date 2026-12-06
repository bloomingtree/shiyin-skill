"""识音本地钢琴卷帘服务。

只监听 127.0.0.1，提供三样东西：
    /                viewer/index.html（本地工作台）
    /api/analysis    analysis.json（本地分析结果）
    /audio           原始音频（支持 Range，可拖动进度）

安全：路由固定，不做目录遍历；不绑定外网；闲置超时自动退出。
"""

import argparse
import json
import os
import signal
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

HERE = os.path.dirname(os.path.abspath(__file__))
VIEWER_DIR = os.path.join(os.path.dirname(HERE), "viewer")

LAST_ACTIVITY = time.time()
AUDIO_PATH = None
ANALYSIS_PATH = None
ANALYSIS_BYTES = b"{}"
TITLE = ""

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".webm": "audio/webm",
}


class ThreadingHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    server_version = "ShiyinLocalView/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 静音
        pass

    def _touch(self):
        global LAST_ACTIVITY
        LAST_ACTIVITY = time.time()

    def _send_bytes(self, payload, content_type, status=200, cache=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        if not cache:
            self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=status)

    def _serve_file(self, path, content_type):
        if not path or not os.path.exists(path):
            self._send_json({"error": "not found", "path": path}, 404)
            return
        size = os.path.getsize(path)
        start, end = 0, size - 1
        status = 200
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            try:
                spec = range_header[len("bytes="):].split(",")[0].strip()
                left, _, right = spec.partition("-")
                if left:
                    start = int(left)
                if right:
                    end = int(right)
                elif left:
                    end = size - 1
                start = max(0, min(start, size - 1))
                end = max(start, min(end, size - 1))
                status = 206
            except (ValueError, TypeError):
                start, end, status = 0, size - 1, 200

        length = max(0, end - start + 1)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.send_header("Cache-Control", "no-store, max-age=0")
        self.end_headers()
        if self.command == "HEAD":
            return

        with open(path, "rb") as handle:
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._touch()
        path = self.path.split("?", 1)[0]

        if path in ("/", "/index.html"):
            self._serve_file(os.path.join(VIEWER_DIR, "index.html"), MIME[".html"])
        elif path == "/app.js":
            self._serve_file(os.path.join(VIEWER_DIR, "app.js"), MIME[".js"])
        elif path == "/style.css":
            self._serve_file(os.path.join(VIEWER_DIR, "style.css"), MIME[".css"])
        elif path == "/favicon.ico":
            self._send_bytes(b"", "image/x-icon", status=204)
        elif path == "/api/analysis":
            self._send_bytes(ANALYSIS_BYTES, MIME[".json"])
        elif path == "/api/health":
            self._send_json({
                "ok": True,
                "dir": os.path.dirname(ANALYSIS_PATH) if ANALYSIS_PATH else None,
                "title": TITLE,
                "audio": AUDIO_PATH,
            })
        elif path == "/audio":
            extension = os.path.splitext(AUDIO_PATH or "")[1].lower()
            self._serve_file(AUDIO_PATH, MIME.get(extension, "application/octet-stream"))
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        self._touch()
        if self.path.split("?", 1)[0] == "/api/shutdown":
            self._send_json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._send_json({"error": "not found"}, 404)


def _idle_watchdog(server, ttl):
    while True:
        time.sleep(30)
        if ttl and time.time() - LAST_ACTIVITY > ttl:
            server.shutdown()
            return


def load_result(result_dir):
    global AUDIO_PATH, ANALYSIS_PATH, ANALYSIS_BYTES, TITLE
    analysis_path = os.path.join(result_dir, "analysis.json")
    if not os.path.exists(analysis_path):
        raise SystemExit("找不到 analysis.json：%s" % analysis_path)
    with open(analysis_path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    ANALYSIS_PATH = analysis_path
    ANALYSIS_BYTES = json.dumps(data, ensure_ascii=False).encode("utf-8")
    TITLE = (data.get("source") or {}).get("title") or ""

    source = data.get("source") or {}
    candidates = [source.get("analysis_audio"), source.get("path")]
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            AUDIO_PATH = candidate
            break
    if not AUDIO_PATH:
        raise SystemExit("分析结果里找不到可用的音频文件（source.analysis_audio / source.path）")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dir", required=True, help="分析结果目录（含 analysis.json）")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ttl", type=int, default=21600, help="闲置多少秒后退出（0=不退出）")
    args = parser.parse_args(argv)

    load_result(os.path.abspath(args.dir))

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    port = server.server_address[1]
    print("VIEW_READY http://%s:%d/  (%s)" % (args.host, port, TITLE), flush=True)

    threading.Thread(target=_idle_watchdog, args=(server, args.ttl), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
