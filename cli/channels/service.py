"""Load channel packages and run their turns on one Holix profile."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from core.channels.contract import Channel, ChannelReply, InboundMessage, transport_name
from core.channels.discovery import discover_channels

from cli.channels.host import ChannelHost
from cli.channels.transports import mount_builtin, serve_grpc

logger = logging.getLogger(__name__)

_services: dict[str, ChannelService] = {}


async def default_agent_factory(profile: str, conversation_id: str) -> Any:
    """Build the same agent a messenger uses, without a Telegram or MAX import."""
    del conversation_id
    import os

    os.environ.setdefault("HOLIX_MESSENGER_HOST", "channel")
    from core.application.profile_runtime import resolve_profile_agent_config
    from core.di import create_agent as di_create_agent
    from core.runtime.step_budget import apply_unlimited_main_agent_steps

    from cli.core import init_profile

    config = init_profile(profile, prompt_key=False)
    runtime = resolve_profile_agent_config(profile, config)
    runtime = runtime.with_overrides(self_extensions_enabled=False)
    runtime = apply_unlimited_main_agent_steps(runtime)
    agent, _container = await di_create_agent(runtime, defer_skill_index=True)
    return agent


class ChannelBindingImpl:
    def __init__(self, service: ChannelService, channel: Channel) -> None:
        self.service = service
        self.channel = channel
        self.profile = service.profile

    async def handle(self, message: InboundMessage) -> ChannelReply:
        return await self.service.handle(self.channel, message)

    def commands(self, locale: str | None = None) -> list[tuple[str, str]]:
        host = self.service.host_for(self.channel, "menu")
        return host.commands(locale)


class ChannelService:
    def __init__(self, profile: str, *, agent_factory: Any = None) -> None:
        self.profile = profile
        self._factory = agent_factory or default_agent_factory
        self.channels: dict[str, Channel] = {}
        self._hosts: dict[tuple[str, str], ChannelHost] = {}
        self._tasks: list[asyncio.Task[Any]] = []
        self._grpc: list[Any] = []

    def add(self, channel: Channel) -> None:
        self.channels[channel.name] = channel

    def load(self) -> list[str]:
        self.channels.clear()
        for channel in discover_channels():
            self.channels[channel.name] = channel
        return list(self.channels)

    def host_for(self, channel: Channel, peer_id: str) -> ChannelHost:
        from cli.channels.host import safe_peer

        peer = safe_peer(peer_id or "menu")
        key = (channel.name, peer)
        host = self._hosts.get(key)
        if host is None:
            host = ChannelHost(
                channel=channel,
                profile=self.profile,
                peer_id=peer,
                agent_factory=self._factory,
            )
            self._hosts[key] = host
        host._bind_advice()
        return host

    async def handle(self, channel: Channel, message: InboundMessage) -> ChannelReply:
        try:
            host = self.host_for(channel, message.peer_id)
        except ValueError as exc:
            return ChannelReply(text=str(exc))
        reply = await host.dispatch(message)
        try:
            await channel.send(message.peer_id, reply)
        except Exception:
            logger.exception("channel %s send failed", channel.name)
        return reply

    def mount(self, app: Any) -> list[str]:
        if getattr(app.state, "holix_channels_mounted", False):
            return list(self.channels)
        mounted: list[str] = []
        for channel in self.channels.values():
            mount_builtin(app, channel, ChannelBindingImpl(self, channel))
            mounted.append(channel.name)
        app.state.holix_channels_mounted = True
        return mounted

    async def start(self) -> None:
        await self.stop()
        for channel in self.channels.values():
            binding = ChannelBindingImpl(self, channel)
            if transport_name(channel) == "grpc" and channel.grpc_bind:
                server = await serve_grpc(channel, binding)
                self._grpc.append(server)
            run_func = getattr(channel.run, "__func__", None)
            # holix_sdk.Channel.run is a different function with the same qualname.
            if run_func is Channel.run or getattr(run_func, "__qualname__", "") == "Channel.run":
                continue
            self._tasks.append(
                asyncio.create_task(channel.run(binding), name=f"holix-channel-{channel.name}")
            )

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tasks.clear()
        for server in self._grpc:
            try:
                await server.stop(grace=0)
            except Exception:
                logger.exception("channel grpc stop failed")
        self._grpc.clear()


def get_channel_service(profile: str, *, agent_factory: Any = None) -> ChannelService:
    service = _services.get(profile)
    if service is None:
        service = ChannelService(profile, agent_factory=agent_factory)
        _services[profile] = service
    elif agent_factory is not None:
        service._factory = agent_factory
    return service


def mount_profile_channels(app: Any, profile: str) -> list[str]:
    service = get_channel_service(profile)
    service.load()
    return service.mount(app)


async def start_profile_channels(profile: str) -> None:
    service = get_channel_service(profile)
    if not service.channels:
        service.load()
    await service.start()


async def stop_profile_channels(profile: str) -> None:
    service = _services.get(profile)
    if service is not None:
        await service.stop()
