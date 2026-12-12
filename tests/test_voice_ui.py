"""The conversation page is an extension, not a gateway route."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import holix_voice_ui
from api.routers.voice_live import router
from holix_voice_ui.server import VoiceUIServer, profile_name, render_page, with_profile


def test_gateway_keeps_the_dialogue_and_not_the_page() -> None:
    paths = {getattr(route, "path", "") for route in router.routes}
    assert "/v1/voice/live" in paths
    assert "/v1/voice/settings" in paths
    assert "/v1/voice/media/{token}" in paths
    assert "/v1/voice/print" in paths
    assert "/v1/voice" not in paths


def test_page_points_at_the_gateway(monkeypatch) -> None:
    bundled = Path(holix_voice_ui.__file__).resolve().parent / "page.html"
    monkeypatch.setattr("holix_voice_ui.server.page_file", lambda: bundled)
    html = render_page("http://127.0.0.1:8000/").decode()
    assert "http://127.0.0.1:8000" in html
    assert "__HOLIX_GATEWAY__" not in html
    assert 'id="profile"' in html
    assert 'value="default"' in html
    assert "const profileName = link.profile" in html
    assert "/v1/voice/live?sample_rate=16000&profile=" in html
    assert 'id="profilename">default<' in html
    assert "__HOLIX_PROFILE__" not in html
    assert profile_name("lab") == "lab"
    assert with_profile("/v1/voice/print", "lab") == "/v1/voice/print?profile=lab"
    assert "Разрешить" in html
    assert "Запретить" in html
    chat = html.split('<aside class="panel"', 1)[1].split("</aside>", 1)[0]
    assert 'id="log"' in chat
    assert 'id="phrase"' in chat
    assert chat.index('id="log"') < chat.index('id="phrase"')
    assert 'id="voice"' not in chat
    assert 'id="settings"' in html
    assert 'id="model"' in html
    setup = html.split('id="setup"', 1)[1]
    assert 'id="voice"' in setup
    assert 'id="gateway"' in setup
    assert 'id="apikey"' in setup
    assert 'id="permits"' in setup
    assert 'id="devicecall"' in setup
    dock = html.split('<div class="dock">', 1)[1].split("</section>", 1)[0]
    assert 'id="apikey"' not in dock
    assert 'id="key"' not in html
    assert "Скрыть" in chat
    assert 'id="showchat"' in html
    assert 'class="chat-tab"' in html
    assert "function noteFresh(" in html
    assert 'dataset.fresh = "on"' in html
    assert 'class="core-start"' in html
    assert 'id="traytoggle"' in html
    assert "Запомнить голос" in html
    assert "function rememberVoice(" in html
    assert 'id="halo"' in html
    assert "function paintVoice(" in html
    assert "function cutIfSpeaking(" in html
    assert "function micLooksVoiced(" in html
    assert "function holixDevice(" in html
    assert 'id="devicecall"' in html
    assert 'id="devicebox"' in html
    assert "getByteTimeDomainData" in html
    assert 'id="eq"' not in html
    assert "Фраза 1 из 4" in html
    assert "Привет, это мой голос" in html
    assert "Прочитайте фразу вслух" in html
    assert 'data-chat="off"' in html
    assert 'id="call"' in html.split('class="core"', 1)[1].split("</div>", 1)[0]
    assert 'class="orbit"' in html
    assert "setExec" in html
    assert "setToolPhase" in html
    assert "renderMarkdown" in html
    assert "showMedia" in html
    assert 'msg.type === "replay"' in html
    assert "socketGen" in html
    assert "mine !== socketGen" in html
    assert "async function watch(" in html
    assert "hangup" in html


def test_voice_ui_serves_only_the_page() -> None:
    httpd = VoiceUIServer("127.0.0.1", 0, "http://127.0.0.1:8000")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=3) as response:
            body = response.read().decode()
            assert response.status == 200
            assert "Holix" in body
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/other", timeout=3)
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        else:
            raise AssertionError("unknown path should be missing")
    finally:
        httpd.shutdown()
        thread.join(timeout=3)
        httpd.server_close()


class _SettingsGateway(BaseHTTPRequestHandler):
    seen: dict[str, object] = {}

    def do_GET(self) -> None:  # noqa: N802
        assert self.path.startswith("/v1/voice/settings?profile=default")
        _SettingsGateway.seen["key"] = self.headers.get("X-API-Key")
        body = b'{"voice":"baya","show_chat":true,"voices":[]}'
        self._send(200, body)

    def do_PUT(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        _SettingsGateway.seen["body"] = self.rfile.read(length)
        self._send(200, b'{"voice":"aidar","show_chat":false}')

    def _send(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


class _MediaGateway(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        assert self.path == "/v1/voice/media/abcdefghij"
        assert self.headers.get("X-API-Key") == "hx_test"
        body = b"\x89PNG\r\n"
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def test_media_proxy_forwards_the_file() -> None:
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), _MediaGateway)
    gate = threading.Thread(target=gateway.serve_forever, daemon=True)
    gate.start()
    httpd = VoiceUIServer("127.0.0.1", 0, f"http://127.0.0.1:{gateway.server_address[1]}")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/media/abcdefghij",
            headers={"X-API-Key": "hx_test"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            assert response.status == 200
            assert response.headers.get("Content-Type") == "image/png"
            assert response.read().startswith(b"\x89PNG")
    finally:
        httpd.shutdown()
        gateway.shutdown()
        thread.join(timeout=3)
        gate.join(timeout=3)
        httpd.server_close()
        gateway.server_close()


class _PrintGateway(BaseHTTPRequestHandler):
    seen: dict[str, object] = {}

    def do_GET(self) -> None:  # noqa: N802
        assert self.path == "/v1/voice/print?profile=default"
        self._send(200, b'{"enrolled":false}')

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or "0")
        _PrintGateway.seen["body"] = self.rfile.read(length)
        _PrintGateway.seen["type"] = self.headers.get("Content-Type")
        self._send(200, b'{"enrolled":true}')

    def _send(self, status: int, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        return


def test_print_proxy_forwards_the_recording() -> None:
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), _PrintGateway)
    gate = threading.Thread(target=gateway.serve_forever, daemon=True)
    gate.start()
    httpd = VoiceUIServer("127.0.0.1", 0, f"http://127.0.0.1:{gateway.server_address[1]}")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/print", timeout=3) as response:
            assert json.loads(response.read())["enrolled"] is False
        put = urllib.request.Request(
            f"http://127.0.0.1:{port}/print",
            data=b"RIFF" + b"\x00" * 40,
            headers={"Content-Type": "audio/wav", "X-API-Key": "hx_test"},
            method="POST",
        )
        with urllib.request.urlopen(put, timeout=3) as response:
            assert json.loads(response.read())["enrolled"] is True
        assert _PrintGateway.seen["body"].startswith(b"RIFF")
        assert _PrintGateway.seen["type"] == "audio/wav"
    finally:
        httpd.shutdown()
        gateway.shutdown()
        thread.join(timeout=3)
        gate.join(timeout=3)
        httpd.server_close()
        gateway.server_close()


def test_settings_proxy_forwards_the_key_and_body() -> None:
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), _SettingsGateway)
    gate = threading.Thread(target=gateway.serve_forever, daemon=True)
    gate.start()
    httpd = VoiceUIServer("127.0.0.1", 0, f"http://127.0.0.1:{gateway.server_address[1]}")
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        port = httpd.server_address[1]
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/settings",
            headers={"X-API-Key": "hx_test"},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            assert json.loads(response.read())["voice"] == "baya"
        assert _SettingsGateway.seen["key"] == "hx_test"
        put = urllib.request.Request(
            f"http://127.0.0.1:{port}/settings",
            data=b'{"voice":"aidar","show_chat":false}',
            headers={"Content-Type": "application/json"},
            method="PUT",
        )
        with urllib.request.urlopen(put, timeout=3) as response:
            assert json.loads(response.read())["show_chat"] is False
        assert b"aidar" in _SettingsGateway.seen["body"]
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/media/short", timeout=3)
        except urllib.error.HTTPError as exc:
            assert exc.code == 404
        else:
            raise AssertionError("a short media token should be missing")
    finally:
        httpd.shutdown()
        gateway.shutdown()
        thread.join(timeout=3)
        gate.join(timeout=3)
        httpd.server_close()
        gateway.server_close()
