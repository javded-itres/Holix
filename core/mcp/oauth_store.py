"""OAuth tokens for a remote MCP server, refreshed before the bridge starts.

Tokens live under ``profiles/<profile>/data/mcp-oauth/<server>.json`` and are
not written into the profile config. The file is AES-256-GCM. The 32-byte
seal sits beside it in ``.seal`` (mode ``0600``). A plain JSON file from an
earlier local build is still read, then rewritten sealed. ``holix mcp login``
fills the file. ``bridge_http_to_stdio`` reads a fresh access token into the
child environment.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

logger = logging.getLogger(__name__)

_SKEW_S = 60
_MAGIC = b"HXOA1"
_NONCE = 12
_SEAL_LEN = 32


@dataclass
class OAuthToken:
    access_token: str
    refresh_token: str
    expires_at: float
    token_endpoint: str
    client_id: str
    client_secret: str = ""

    def expired(self, now: float | None = None) -> bool:
        moment = time.time() if now is None else now
        return moment >= (self.expires_at - _SKEW_S)

    def as_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
            "token_endpoint": self.token_endpoint,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }


def token_path(profile: str, server: str) -> Path:
    from core.profile import ProfileManager
    from core.profile.names import validate_profile_name

    root = ProfileManager().get_profile_dir(validate_profile_name(profile))
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in (server or "server"))
    return root / "data" / "mcp-oauth" / f"{safe}.json"


def _seal_path(directory: Path) -> Path:
    return directory / ".seal"


def _load_seal(directory: Path) -> bytes:
    path = _seal_path(directory)
    try:
        raw = path.read_bytes()
    except OSError:
        raw = b""
    if len(raw) == _SEAL_LEN:
        return raw
    directory.mkdir(parents=True, exist_ok=True)
    material = os.urandom(_SEAL_LEN)
    path.write_bytes(material)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return material


def _close_blob(material: bytes, plain: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    box = AESGCM(material).encrypt(nonce, plain, None)
    return _MAGIC + nonce + box


def _open_blob(material: bytes, blob: bytes) -> bytes:
    if len(blob) < len(_MAGIC) + _NONCE + 16 or not blob.startswith(_MAGIC):
        raise ValueError("sealed token is truncated")
    offset = len(_MAGIC)
    nonce = blob[offset : offset + _NONCE]
    return AESGCM(material).decrypt(nonce, blob[offset + _NONCE :], None)


def _token_from_mapping(data: dict[str, Any]) -> OAuthToken | None:
    access = str(data.get("access_token") or "")
    refresh = str(data.get("refresh_token") or "")
    endpoint = str(data.get("token_endpoint") or "")
    client_id = str(data.get("client_id") or "")
    if not access or not endpoint or not client_id:
        return None
    try:
        expires = float(data.get("expires_at") or 0)
    except (TypeError, ValueError):
        expires = 0
    return OAuthToken(
        access_token=access,
        refresh_token=refresh,
        expires_at=expires,
        token_endpoint=endpoint,
        client_id=client_id,
        client_secret=str(data.get("client_secret") or ""),
    )


def load_token(profile: str, server: str) -> OAuthToken | None:
    path = token_path(profile, server)
    if not path.is_file():
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    sealed = raw.startswith(_MAGIC)
    try:
        if sealed:
            parsed = json.loads(_open_blob(_load_seal(path.parent), raw))
        else:
            parsed = json.loads(raw)
    except (OSError, ValueError, json.JSONDecodeError, UnicodeError, InvalidTag):
        return None
    if not isinstance(parsed, dict):
        return None
    found = _token_from_mapping(parsed)
    if found is not None and not sealed:
        save_token(profile, server, found)
    return found


def save_token(profile: str, server: str, token: OAuthToken) -> None:
    path = token_path(profile, server)
    path.parent.mkdir(parents=True, exist_ok=True)
    material = _load_seal(path.parent)
    plain = json.dumps(token.as_dict(), separators=(",", ":")).encode("utf-8")
    path.write_bytes(_close_blob(material, plain))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _post_form(url: str, form: dict[str, str], *, timeout: float = 20.0) -> dict[str, Any]:
    body = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw or "{}")
    if not isinstance(data, dict):
        raise ValueError("token endpoint did not return an object")
    return data


def refresh_token(token: OAuthToken, *, post=None) -> OAuthToken:
    """Exchange the refresh token. The caller saves the result."""
    if not token.refresh_token:
        raise ValueError("no refresh token")
    form = {
        "grant_type": "refresh_token",
        "refresh_token": token.refresh_token,
        "client_id": token.client_id,
    }
    if token.client_secret:
        form["client_secret"] = token.client_secret
    sender = post or _post_form
    try:
        data = sender(token.token_endpoint, form)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        raise ValueError(f"refresh failed: HTTP {exc.code} {detail}") from exc
    access = str(data.get("access_token") or "")
    if not access:
        raise ValueError("refresh response has no access_token")
    expires_in = data.get("expires_in")
    try:
        ttl = float(expires_in) if expires_in is not None else 3600
    except (TypeError, ValueError):
        ttl = 3600
    return OAuthToken(
        access_token=access,
        refresh_token=str(data.get("refresh_token") or token.refresh_token),
        expires_at=time.time() + max(30.0, ttl),
        token_endpoint=token.token_endpoint,
        client_id=token.client_id,
        client_secret=token.client_secret,
    )


def fresh_authorization(profile: str, server: str) -> str | None:
    """Bearer header value, refreshing when the access token is near expiry."""
    token = load_token(profile, server)
    if token is None:
        return None
    if token.expired():
        try:
            token = refresh_token(token)
        except Exception as exc:
            logger.warning("MCP OAuth refresh failed for %s: %s", server, exc)
            return None
        save_token(profile, server, token)
    return f"Bearer {token.access_token}"
