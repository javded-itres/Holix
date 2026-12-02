"""MCP OAuth token refresh is injected as an env header, not argv."""

from __future__ import annotations

import json
import os
import stat

import pytest
from core.mcp.config import MCPServerConfig
from core.mcp.oauth_login import OAuthLoginError, discover, register_client
from core.mcp.oauth_store import (
    OAuthToken,
    fresh_authorization,
    load_token,
    refresh_token,
    save_token,
    token_path,
)
from core.mcp.remote_bridge import bridge_http_to_stdio, build_remote_http_config


def test_oauth_flag_round_trips() -> None:
    saved = build_remote_http_config("https://example.com/mcp", oauth=True)
    cfg = MCPServerConfig.from_dict("docs", saved)
    assert cfg.oauth is True
    assert cfg.to_dict()["oauth"] is True
    again = MCPServerConfig.from_dict("docs", cfg.to_dict())
    assert again.oauth is True


def test_refresh_and_bridge_keep_the_bearer_out_of_argv() -> None:
    save_token(
        "default",
        "docs",
        OAuthToken(
            access_token="old",
            refresh_token="refresh-me",
            expires_at=0,
            token_endpoint="https://auth.example/token",
            client_id="holix",
        ),
    )

    def post(url, form):
        assert url == "https://auth.example/token"
        assert form["refresh_token"] == "refresh-me"
        return {"access_token": "new-access", "expires_in": 3600, "refresh_token": "refresh-me"}

    updated = refresh_token(load_token("default", "docs"), post=post)  # type: ignore[arg-type]
    save_token("default", "docs", updated)
    path = token_path("default", "docs")
    raw = path.read_bytes()
    assert raw.startswith(b"HXOA1")
    assert b"new-access" not in raw
    assert b"refresh-me" not in raw
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE((path.parent / ".seal").stat().st_mode) == 0o600
    assert fresh_authorization("default", "docs") == "Bearer new-access"

    cfg = MCPServerConfig.from_dict(
        "docs", build_remote_http_config("https://example.com/mcp", oauth=True)
    )
    launched = bridge_http_to_stdio(cfg, profile="default")
    joined = " ".join(launched.args)
    assert "new-access" not in joined
    assert "Authorization:${MCP_HEADER_Authorization}" in launched.args
    assert launched.env["MCP_HEADER_Authorization"] == "Bearer new-access"


def test_legacy_json_token_is_reread_sealed() -> None:
    path = token_path("default", "legacy")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "access_token": "legacy-access",
                "refresh_token": "legacy-refresh",
                "expires_at": 0,
                "token_endpoint": "https://auth.example/token",
                "client_id": "holix",
            }
        ),
        encoding="utf-8",
    )
    found = load_token("default", "legacy")
    assert found is not None
    assert found.access_token == "legacy-access"
    raw = path.read_bytes()
    assert raw.startswith(b"HXOA1")
    assert b"legacy-access" not in raw


def test_discover_and_register_use_injected_http() -> None:
    pages = {
        "https://mcp.example/.well-known/oauth-protected-resource": {
            "authorization_servers": ["https://auth.example"]
        },
        "https://auth.example/.well-known/oauth-authorization-server": {
            "authorization_endpoint": "https://auth.example/authorize",
            "token_endpoint": "https://auth.example/token",
            "registration_endpoint": "https://auth.example/register",
        },
    }

    def get_json(url, **_kwargs):
        return pages[url]

    meta = discover("https://mcp.example/mcp", get_json=get_json)
    assert meta["token_endpoint"].endswith("/token")

    def post_json(_url, _payload, **_kwargs):
        return {"client_id": "cid"}

    client = register_client(meta, "http://127.0.0.1/callback", post_json=post_json)
    assert client["client_id"] == "cid"


def test_register_without_endpoint_explains_the_static_header() -> None:
    with pytest.raises(OAuthLoginError, match="static Authorization header"):
        register_client({"registration_endpoint": ""}, "http://127.0.0.1/callback")
