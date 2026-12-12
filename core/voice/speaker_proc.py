"""Speaker embedding in a separate interpreter.

The gateway already holds Chroma. Loading onnxruntime in that process
segfaults. This module is started with ``python -m core.voice.speaker_proc WAV``
and prints one JSON vector.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np

_RATE = 16000
_NFFT = 400
_HOP = 160
_WIN = 400


def _samples(path: Path) -> np.ndarray:
    from core.voice.pcm import wav_to_pcm

    pcm, rate = wav_to_pcm(path.read_bytes(), default_rate=_RATE)
    if rate != _RATE:
        from core.voice.pcm import resample_pcm

        pcm = resample_pcm(pcm, rate, _RATE)
    usable = len(pcm) - (len(pcm) % 2)
    if usable < _RATE // 2:
        raise ValueError("Скажите фразу подольше")
    return np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32) / 32768.0


def _filterbank(path: Path) -> np.ndarray:
    raw = path.read_bytes()
    if len(raw) != 80 * 201 * 4:
        raise RuntimeError("speaker filterbank has the wrong size")
    return np.frombuffer(raw, dtype="<f4").reshape(80, 201).astype(np.float64)


def _features(samples: np.ndarray, bank: np.ndarray) -> np.ndarray:
    """SpeechBrain fbank: periodic Hamming, power spectrum, 10*log10, top 80 dB."""
    padded = np.pad(samples, (_NFFT // 2, _NFFT // 2))
    count = 1 + (padded.size - _WIN) // _HOP
    if count < 8:
        raise ValueError("Скажите фразу подольше")
    ramp = np.arange(_WIN, dtype=np.float64)
    window = 0.54 - 0.46 * np.cos(2.0 * np.pi * ramp / _WIN)
    power = np.empty((count, _NFFT // 2 + 1), dtype=np.float64)
    for index in range(count):
        start = index * _HOP
        frame = padded[start : start + _WIN] * window
        spectrum = np.fft.rfft(frame, n=_NFFT)
        power[index] = spectrum.real**2 + spectrum.imag**2
    mel = power @ bank.T
    db = 10.0 * np.log10(np.maximum(mel, 1e-10))
    return np.maximum(db, float(db.max()) - 80.0).astype(np.float32)


def embed(path: Path, model_dir: Path) -> list[float]:
    """Unit embedding for one WAV file."""
    os.environ["HOLIX_COMPANION_PROCESS"] = "1"
    import onnxruntime as ort

    samples = _samples(path)
    features = _features(samples, _filterbank(model_dir / "fbank-80x201-f32.bin"))
    session = ort.InferenceSession(
        str(model_dir / "ecapa-speaker-v1.onnx"),
        providers=["CPUExecutionProvider"],
    )
    embedding = session.run(
        ["embedding"],
        {
            "features": features[None, :, :],
            "feature_lens": np.asarray([features.shape[0]], dtype=np.float32),
        },
    )[0][0]
    vector = np.asarray(embedding, dtype=np.float64)
    norm = float(np.linalg.norm(vector))
    if norm < 1e-8:
        raise ValueError("Скажите фразу подольше")
    unit = vector / norm
    return [round(float(item), 6) for item in unit]


def main(argv: list[str] | None = None) -> int:
    """Embed one WAV file and write the vector to stdout."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m core.voice.speaker_proc WAV", file=sys.stderr)
        return 2
    from core.platform_compat import resolve_holix_home

    model_dir = resolve_holix_home() / "models" / "speaker"
    try:
        vector = embed(Path(args[0]), model_dir)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    sys.stdout.write(json.dumps(vector))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
