"""Standalone local HTTP server for testing the FirstGear chatbox without touching the main site."""

from __future__ import annotations

import argparse
import json
import sys
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from chatbox.assistant import DEFAULT_LEADS_PATH, reply_to_message  # noqa: E402

MAX_BODY_BYTES = 16_384


class ChatboxHandler(BaseHTTPRequestHandler):
    def __init__(self, *args, leads_path: Path = DEFAULT_LEADS_PATH, **kwargs):
        self.leads_path = leads_path
        super().__init__(*args, **kwargs)

    def log_message(self, format, *args):
        # Keep console output clean unless debugging.
        return

    def _send_bytes(self, status: int, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: dict | list) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path == "/":
            html = (BASE_DIR / "sandbox.html").read_bytes()
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html)
            return
        if path == "/static/chatbox.css":
            css = (BASE_DIR / "static" / "chatbox.css").read_bytes()
            self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", css)
            return
        if path == "/static/chatbox.js":
            js = (BASE_DIR / "static" / "chatbox.js").read_bytes()
            self._send_bytes(HTTPStatus.OK, "application/javascript; charset=utf-8", js)
            return
        if path == "/static/voice_call.js":
            js = (BASE_DIR / "static" / "voice_call.js").read_bytes()
            self._send_bytes(HTTPStatus.OK, "application/javascript; charset=utf-8", js)
            return
        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"ok": True})
            return
        if path == "/api/leads":
            leads = []
            if self.leads_path.exists():
                try:
                    leads = json.loads(self.leads_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    leads = []
            self._send_json(HTTPStatus.OK, leads)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path != "/api/chat":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
            return

        if length < 0 or length > MAX_BODY_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload too large"})
            return

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body"})
            return

        if not isinstance(payload, dict):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON object required"})
            return

        message = payload.get("message", "")
        state = payload.get("state")
        if not isinstance(message, str) or (state is not None and not isinstance(state, dict)):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid message or state"})
            return

        result = reply_to_message(message, state, leads_path=self.leads_path)
        self._send_json(HTTPStatus.OK, result)


def make_server(host: str = "127.0.0.1", port: int = 8010, leads_path: Path = DEFAULT_LEADS_PATH):
    handler = partial(ChatboxHandler, leads_path=leads_path)
    return ThreadingHTTPServer((host, port), handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the isolated FirstGear chatbox sandbox server.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    args = parser.parse_args()

    server = make_server(host=args.host, port=args.port)
    print(f"FirstGear chatbox sandbox running at http://{args.host}:{args.port}/ (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
