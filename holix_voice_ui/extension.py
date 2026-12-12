"""Host extension: `holix voice` serves the conversation page on its own port."""

from __future__ import annotations

from typing import Any

import typer

from holix_voice_ui.server import DEFAULT_GATEWAY, DEFAULT_PORT, port_is_free, serve


class VoiceUIExtension:
    name = "voice_ui"
    version = "0.1.0"
    requires_holix = ">=1.1.0"
    description = "Conversation page, started separately from the gateway"
    capabilities = frozenset({"cli"})
    permissions = frozenset({"network"})

    def register_cli(self, app: Any) -> None:
        @app.command("voice")
        def voice(
            ctx: typer.Context,
            host: str = typer.Option("127.0.0.1", "--host", help="Address for the page"),
            port: int = typer.Option(DEFAULT_PORT, "--port", help="Port for the page"),
            gateway: str = typer.Option(
                DEFAULT_GATEWAY,
                "--gateway",
                help="Holix gateway that still owns the live dialogue",
            ),
        ) -> None:
            """Open the conversation page for the selected profile."""
            from holix_voice_ui.server import profile_name

            chosen = "default"
            if isinstance(ctx.obj, dict) and ctx.obj.get("profile"):
                chosen = str(ctx.obj["profile"])
            try:
                chosen = profile_name(chosen)
            except ValueError as exc:
                typer.echo(str(exc))
                raise typer.Exit(1) from exc
            if not port_is_free(host, port):
                typer.echo(f"Port {port} is already in use")
                raise typer.Exit(1)
            serve(host, port, gateway, chosen)


def get_extension() -> VoiceUIExtension:
    return VoiceUIExtension()
