from __future__ import annotations

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from scale_sync.google_health import (
    GoogleHealthError,
    authorization_url,
    exchange_code,
    load_client_secrets,
    new_pkce,
    save_token,
)
from scale_sync.service import ScaleService

STATIC = Path(__file__).with_name("static") / "index.html"


class StatusServer:
    def __init__(self, service: ScaleService):
        self.service = service
        self.oauth: dict[str, str] = {}
        self.httpd: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        service = self.service
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args) -> None:
                return

            def _send(self, status: int, body: bytes, content_type: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def _json(self, status: int, payload: dict) -> None:
                self._send(status, json.dumps(payload).encode(), "application/json")

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path in {"/", "/index.html"}:
                    self._send(200, STATIC.read_bytes(), "text/html; charset=utf-8")
                    return
                if parsed.path == "/api/status":
                    self._json(200, service.status())
                    return
                if parsed.path == "/auth/google":
                    self._start_oauth()
                    return
                if parsed.path == "/oauth/callback":
                    self._finish_oauth(parse_qs(parsed.query))
                    return
                self._json(404, {"error": "not found"})

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                if parsed.path == "/api/demo" and service.demo:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(length) if length else b"{}"
                    payload = json.loads(raw.decode() or "{}")
                    weight = float(payload.get("weightKg") or 72.4)
                    impedance = payload.get("impedanceOhm")
                    reading = service.record_demo(weight, None if impedance in (None, "") else float(impedance))
                    self._json(200, {"id": reading.id, "weightKg": reading.weight_kg})
                    return
                self._json(404, {"error": "not found"})

            def _redirect(self, location: str) -> None:
                self.send_response(302)
                self.send_header("Location", location)
                self.end_headers()

            def _start_oauth(self) -> None:
                if not service.config.client_secrets.exists():
                    self._json(400, {"error": "client_secret.json is missing"})
                    return
                try:
                    client_id, _secret = load_client_secrets(service.config.client_secrets)
                except GoogleHealthError as exc:
                    self._json(400, {"error": str(exc)})
                    return
                verifier, challenge = new_pkce()
                state = secrets.token_urlsafe(16)
                redirect = _redirect_uri(service)
                owner.oauth = {"state": state, "verifier": verifier, "redirect": redirect}
                self._redirect(authorization_url(client_id, redirect, state, challenge))

            def _finish_oauth(self, query: dict[str, list[str]]) -> None:
                if query.get("error"):
                    self._send(400, f"Google authorization failed: {query['error'][0]}".encode(), "text/plain")
                    return
                state = (query.get("state") or [""])[0]
                code = (query.get("code") or [""])[0]
                if not code or state != owner.oauth.get("state"):
                    self._send(400, b"OAuth state mismatch. Start the connection again.", "text/plain")
                    return
                try:
                    client_id, client_secret = load_client_secrets(service.config.client_secrets)
                    token = exchange_code(
                        client_id=client_id,
                        client_secret=client_secret,
                        code=code,
                        redirect_uri=owner.oauth["redirect"],
                        verifier=owner.oauth["verifier"],
                    )
                    save_token(service.config.token_path, token)
                    service._client = None
                    client = service.google_client()
                    if client is not None:
                        client.identity()
                except GoogleHealthError as exc:
                    message = str(exc)
                    if exc.reason == "ACCOUNT_NOT_LINKED":
                        message = "Signed in, but this Google account is not linked to Google Health. Open the Google Health app, sign in, then connect again."
                    self._send(400, message.encode(), "text/plain; charset=utf-8")
                    return
                owner.oauth = {}
                self._redirect("/")

        host = service.config.listen_host
        port = service.config.listen_port
        self.httpd = ThreadingHTTPServer((host, port), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, name="scale-sync-http", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()


def _redirect_uri(service: ScaleService) -> str:
    host = service.config.listen_host
    if host in {"0.0.0.0", "::"}:
        host = "127.0.0.1"
    return f"http://{host}:{service.config.listen_port}/oauth/callback"
