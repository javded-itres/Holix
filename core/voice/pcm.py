"""PCM16 helpers for live voice. Samples are little-endian signed 16-bit mono."""

from __future__ import annotations

import array
import struct
import sys


def pcm_rms(pcm: bytes) -> float:
    """Root-mean-square of a PCM16 buffer. Empty input is 0."""
    count = len(pcm) // 2
    if count <= 0:
        return 0.0
    total = 0
    for index in range(0, count * 2, 2):
        sample = int.from_bytes(pcm[index : index + 2], "little", signed=True)
        total += sample * sample
    return (total / count) ** 0.5


def pcm_is_voiced(pcm: bytes, sample_rate: int) -> bool:
    """True when a frame has a pitch in the spoken range.

    A nearby voice repeats every few milliseconds. Hiss, clicks and a high
    buzz do not, so they must not count as the caller talking over the agent.
    """
    if sample_rate < 4000:
        return False
    usable = len(pcm) - (len(pcm) % 2)
    samples = array.array("h")
    samples.frombytes(pcm[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    count = len(samples)
    if count < 64:
        return False
    mean = sum(samples) / count
    centered = [sample - mean for sample in samples]
    energy = sum(sample * sample for sample in centered)
    if energy <= 0:
        return False
    min_lag = max(2, int(sample_rate / 340))
    max_lag = min(count - 2, int(sample_rate / 85))
    if max_lag <= min_lag:
        return False
    best = 0.0
    for lag in range(min_lag, max_lag + 1, 2):
        corr = 0.0
        last = count - lag
        for index in range(last):
            corr += centered[index] * centered[index + lag]
        if corr > best:
            best = corr
    return best / energy >= 0.32


def resample_pcm(pcm: bytes, source_rate: int, target_rate: int) -> bytes:
    """Linear resample. Same rate returns the even-length prefix unchanged."""
    if source_rate <= 0 or target_rate <= 0:
        raise ValueError("sample rate must be positive")
    usable = len(pcm) - (len(pcm) % 2)
    if usable == 0 or source_rate == target_rate:
        return pcm[:usable]
    samples = array.array("h")
    samples.frombytes(pcm[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    src_len = len(samples)
    dst_len = max(1, int(src_len * target_rate / source_rate))
    if src_len == 1:
        out = array.array("h", [samples[0]] * dst_len)
    else:
        scale = (src_len - 1) / max(dst_len - 1, 1)
        out = array.array("h")
        for index in range(dst_len):
            position = index * scale
            left = int(position)
            frac = position - left
            right = min(left + 1, src_len - 1)
            mixed = samples[left] + (samples[right] - samples[left]) * frac
            out.append(max(-32768, min(32767, int(mixed))))
    if sys.byteorder != "little":
        out.byteswap()
    return out.tobytes()


def pcm_to_wav(pcm: bytes, sample_rate: int) -> bytes:
    """Wrap PCM16 mono in a WAV container."""
    payload = pcm[: len(pcm) - (len(pcm) % 2)]
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(payload),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        len(payload),
    )
    return header + payload


def wav_to_pcm(blob: bytes, *, default_rate: int) -> tuple[bytes, int]:
    """Return PCM16 and sample rate. Raw input is treated as ``default_rate``."""
    if len(blob) < 44 or blob[:4] != b"RIFF" or blob[8:12] != b"WAVE":
        return blob, default_rate
    offset = 12
    rate = default_rate
    channels = 1
    width = 16
    while offset + 8 <= len(blob):
        chunk = blob[offset : offset + 4]
        size = int.from_bytes(blob[offset + 4 : offset + 8], "little")
        start = offset + 8
        data = blob[start : start + size]
        if chunk == b"fmt " and len(data) >= 16:
            channels = int.from_bytes(data[2:4], "little")
            rate = int.from_bytes(data[4:8], "little") or default_rate
            width = int.from_bytes(data[14:16], "little")
        elif chunk == b"data":
            if width != 16 or channels != 1:
                raise ValueError("live voice expects mono PCM16")
            return data[: len(data) - (len(data) % 2)], rate
        offset = start + size + (size % 2)
    return b"", rate


def take_spoken_piece(buffer: str, *, min_chars: int = 12, max_chars: int = 160) -> tuple[str, str]:
    """Split one speakable piece from the front of an assistant buffer."""
    for index, char in enumerate(buffer):
        if char in ".!?…" and index + 1 >= min_chars:
            return buffer[: index + 1].strip(), buffer[index + 1 :].lstrip()
        if char == "\n" and buffer[:index].strip():
            return buffer[:index].strip(), buffer[index + 1 :]
    if len(buffer) >= max_chars:
        cut = buffer.rfind(" ", 0, max_chars)
        if cut < min_chars:
            cut = max_chars
        return buffer[:cut].strip(), buffer[cut:].lstrip()
    return "", buffer
