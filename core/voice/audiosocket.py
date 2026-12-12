"""Asterisk AudioSocket transport.

Asterisk sends a 3-byte header (type, big-endian length) and then the payload.
Type 0x01 is the call UUID, 0x10 is signed linear 8 kHz audio, 0x00 hangs up.
Outbound audio uses the same 0x10 frames.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from core.voice.live import LiveVoiceSession

logger = logging.getLogger(__name__)

HANGUP = 0x00
UUID = 0x01
AUDIO = 0x10
ERROR = 0xFF

SessionFactory = Callable[[str], Awaitable[LiveVoiceSession]]


def encode_packet(kind: int, payload: bytes = b"") -> bytes:
    if len(payload) > 65535:
        raise ValueError("AudioSocket payload is longer than 65535 bytes")
    return bytes((kind,)) + len(payload).to_bytes(2, "big") + payload


async def read_packet(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    header = await reader.readexactly(3)
    kind = header[0]
    length = int.from_bytes(header[1:3], "big")
    payload = await reader.readexactly(length) if length else b""
    return kind, payload


def conversation_id_from_uuid(payload: bytes) -> str:
    if len(payload) == 16:
        return payload.hex()
    text = payload.decode("ascii", errors="ignore").strip()
    if text:
        return text
    raise ValueError("AudioSocket UUID is empty")


async def handle_audiosocket(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    factory: SessionFactory,
) -> None:
    """Serve one Asterisk call until hangup."""
    session: LiveVoiceSession | None = None
    outbound: asyncio.Task[None] | None = None
    try:
        kind, payload = await read_packet(reader)
        if kind != UUID:
            writer.write(encode_packet(ERROR, b"expected uuid"))
            await writer.drain()
            return
        session = await factory(conversation_id_from_uuid(payload))
        outbound = asyncio.create_task(_write_audio(writer, session), name="holix-audiosocket-out")

        while True:
            kind, payload = await read_packet(reader)
            if kind == HANGUP:
                break
            if kind == AUDIO and payload:
                session.push_pcm(payload)
            elif kind == ERROR:
                logger.warning("AudioSocket error from Asterisk: %s", payload[:200])
                break
    except (asyncio.IncompleteReadError, ConnectionError):
        logger.info("AudioSocket peer closed")
    finally:
        if session is not None:
            session.close()
        if outbound is not None:
            try:
                await outbound
            except asyncio.CancelledError:
                pass
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            logger.debug("AudioSocket writer close failed", exc_info=True)


async def _write_audio(writer: asyncio.StreamWriter, session: LiveVoiceSession) -> None:
    async for event in session.events():
        if event.type != "audio" or not event.pcm:
            continue
        try:
            writer.write(encode_packet(AUDIO, event.pcm))
            await writer.drain()
        except (ConnectionError, RuntimeError):
            session.close()
            return


async def start_audiosocket_server(
    host: str,
    port: int,
    factory: SessionFactory,
) -> asyncio.Server:
    """Listen for Asterisk ``AudioSocket(uuid, host:port)`` connections."""

    async def on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await handle_audiosocket(reader, writer, factory)

    server = await asyncio.start_server(on_client, host, port)
    bound = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
    logger.info("Holix AudioSocket listening on %s", bound)
    return server
