"""Browser login for a remote MCP server that speaks OAuth (PKCE).

Discovery follows the MCP authorization draft: protected-resource metadata,
then the authorization server metadata, then dynamic client registration.
Tokens are stored by :mod:`core.mcp.oauth_store`.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

from core.mcp.oauth_store import OAuthToken, save_token


class OAuthLoginError(RuntimeError):
    pass


def _get_json(url: str, *, timeout: float = 20.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as exc:
        raise OAuthLoginError(f"GET {url} failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise OAuthLoginError(f"GET {url} failed: {exc.reason}") from exc
    if not isinstance(data, dict):
        raise OAuthLoginError(f"GET {url} did not return an object")
    return data


def _post_json(url: str, payload: dict[str, Any], *, timeout: float = 20.0) -> dict[str, Any]:
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise OAuthLoginError(f"POST {url} failed: HTTP {exc.code} {detail}") from exc
    if not isinstance(data, dict):
        raise OAuthLoginError(f"POST {url} did not return an object")
    return data


def _post_form(url: str, form: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise OAuthLoginError(f"token exchange failed: HTTP {exc.code} {detail}") from exc
    if not isinstance(data, dict):
        raise OAuthLoginError("token endpoint did not return an object")
    return data


def discover(mcp_url: str, *, get_json: Callable[..., dict] | None = None) -> dict[str, Any]:
    """Return authorization endpoints for an MCP HTTP URL."""
    fetch = get_json or _get_json
    parsed = urllib.parse.urlparse(mcp_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise OAuthLoginError("MCP URL must be http(s)")
    origin = f"{parsed.scheme}://{parsed.netloc}"
    resource = fetch(f"{origin}/.well-known/oauth-protected-resource")
    servers = resource.get("authorization_servers") or []
    if not servers:
        raise OAuthLoginError("protected-resource metadata has no authorization server")
    issuer = str(servers[0]).rstrip("/")
    meta = fetch(f"{issuer}/.well-known/oauth-authorization-server")
    authorize = str(meta.get("authorization_endpoint") or "")
    token = str(meta.get("token_endpoint") or "")
    if not authorize or not token:
        raise OAuthLoginError("authorization server metadata is missing endpoints")
    return {
        "authorization_endpoint": authorize,
        "token_endpoint": token,
        "registration_endpoint": str(meta.get("registration_endpoint") or ""),
    }


def register_client(
    meta: dict[str, Any],
    redirect: str,
    *,
    post_json: Callable[..., dict] | None = None,
) -> dict[str, str]:
    endpoint = str(meta.get("registration_endpoint") or "")
    if not endpoint:
        raise OAuthLoginError(
            "this server has no dynamic client registration; "
            "pass a static Authorization header instead"
        )
    poster = post_json or _post_json
    created = poster(
        endpoint,
        {
            "client_name": "Holix",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        },
    )
    client_id = str(created.get("client_id") or "")
    if not client_id:
        raise OAuthLoginError("registration did not return client_id")
    return {
        "client_id": client_id,
        "client_secret": str(created.get("client_secret") or ""),
    }


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).decode().rstrip("=")
    return verifier, challenge


def authorize_url(
    meta: dict[str, Any],
    *,
    client_id: str,
    redirect: str,
    challenge: str,
) -> str:
    query = urllib.parse.urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{meta['authorization_endpoint']}?{query}"


def exchange_code(
    meta: dict[str, Any],
    *,
    client_id: str,
    client_secret: str = "",
    code: str,
    redirect: str,
    verifier: str,
    post_form: Callable[..., dict] | None = None,
) -> OAuthToken:
    poster = post_form or _post_form
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect,
        "client_id": client_id,
        "code_verifier": verifier,
    }
    if client_secret:
        form["client_secret"] = client_secret
    data = poster(str(meta["token_endpoint"]), form)
    access = str(data.get("access_token") or "")
    if not access:
        raise OAuthLoginError("token response has no access_token")
    try:
        ttl = float(data.get("expires_in") or 3600)
    except (TypeError, ValueError):
        ttl = 3600
    return OAuthToken(
        access_token=access,
        refresh_token=str(data.get("refresh_token") or ""),
        expires_at=time.time() + max(30.0, ttl),
        token_endpoint=str(meta["token_endpoint"]),
        client_id=client_id,
        client_secret=client_secret,
    )


def login_interactive(
    profile: str,
    server: str,
    mcp_url: str,
    *,
    open_browser: Callable[[str], object] | None = None,
) -> OAuthToken:
    """Discover, register, open a browser, and wait for the loopback redirect."""
    meta = discover(mcp_url)
    verifier, challenge = pkce_pair()
    box: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            box["code"] = (query.get("code") or [""])[0]
            box["error"] = (query.get("error") or [""])[0]
            body = b"Holix MCP login finished. You can close this tab."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt: str, *args: object) -> None:
            return

    listener = HTTPServer(("127.0.0.1", 0), Handler)
    port = int(listener.server_address[1])
    redirect = f"http://127.0.0.1:{port}/callback"
    client = register_client(meta, redirect)
    url = authorize_url(
        meta,
        client_id=client["client_id"],
        redirect=redirect,
        challenge=challenge,
    )
    (open_browser or webbrowser.open)(url)

    def serve() -> None:
        listener.timeout = 180
        listener.handle_request()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    thread.join(181)
    listener.server_close()
    if box.get("error"):
        raise OAuthLoginError(box["error"])
    code = box.get("code") or ""
    if not code:
        raise OAuthLoginError("no authorization code (the browser step timed out)")
    token = exchange_code(
        meta,
        client_id=client["client_id"],
        client_secret=client.get("client_secret") or "",
        code=code,
        redirect=redirect,
        verifier=verifier,
    )
    save_token(profile, server, token)
    return token
