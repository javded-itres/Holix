"""One remembered voice for spoken commands.

The profile keeps a short print, not the recording. Until a voice is saved,
the microphone works as before. After that, a different voice does not start
a command and does not stop a running tool.

When the ECAPA model is installed under the Holix home, the print is a
192-d embedding from a companion process. Tests and machines without that
model keep a spectral print.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

_RATE = 16000
_FRAME = 400
_HOP = 160
_FFT = 512
_MEL = 26
_MFCC = 13
_MIN_FRAMES = 20
_REMEMBER_SECONDS = 0.45
_PHRASE_COUNT = 4
_SPECTRAL_THRESHOLD = 0.90
_ECAPA_THRESHOLD = 0.62
_MEL_BANK: np.ndarray | None = None


def _model_dir() -> Path:
    from core.platform_compat import resolve_holix_home

    return resolve_holix_home() / "models" / "speaker"


def _active_kind() -> str:
    root = _model_dir()
    ready = (root / "ecapa-speaker-v1.onnx").is_file() and (root / "fbank-80x201-f32.bin").is_file()
    return "ecapa" if ready else "spectral"


def _samples(pcm: bytes, sample_rate: int) -> np.ndarray:
    if sample_rate != _RATE:
        from core.voice.pcm import resample_pcm

        pcm = resample_pcm(pcm, sample_rate, _RATE)
    usable = len(pcm) - (len(pcm) % 2)
    if usable <= 0:
        return np.zeros(0, dtype=np.float32)
    data = np.frombuffer(pcm[:usable], dtype="<i2").astype(np.float32)
    return data / 32768.0


def _hz_to_mel(hz: float) -> float:
    return 2595.0 * np.log10(1.0 + hz / 700.0)


def _mel_bank() -> np.ndarray:
    global _MEL_BANK
    if _MEL_BANK is not None:
        return _MEL_BANK
    low = _hz_to_mel(80.0)
    high = _hz_to_mel(_RATE / 2)
    points = np.linspace(low, high, _MEL + 2)
    hz = 700.0 * (10 ** (points / 2595.0) - 1.0)
    bins = np.floor((_FFT + 1) * hz / _RATE).astype(int)
    bank = np.zeros((_MEL, _FFT // 2 + 1), dtype=np.float64)
    for index in range(_MEL):
        left, center, right = int(bins[index]), int(bins[index + 1]), int(bins[index + 2])
        if center <= left or right <= center:
            continue
        for bin_index in range(left, center):
            bank[index, bin_index] = (bin_index - left) / (center - left)
        for bin_index in range(center, right):
            bank[index, bin_index] = (right - bin_index) / (right - center)
    _MEL_BANK = bank
    return bank


def _dct(rows: np.ndarray) -> np.ndarray:
    count = rows.shape[0]
    basis = np.arange(count)
    angles = np.pi * (basis[:, None] + 0.5) * basis[None, :] / count
    return np.cos(angles) @ rows


def _spectral_vector(pcm: bytes, sample_rate: int) -> np.ndarray:
    samples = _samples(pcm, sample_rate)
    if samples.size < _FRAME + _HOP * (_MIN_FRAMES - 1):
        raise ValueError("Скажите фразу подольше")
    emphasized = np.empty_like(samples)
    emphasized[0] = samples[0]
    emphasized[1:] = samples[1:] - 0.97 * samples[:-1]
    count = 1 + (emphasized.size - _FRAME) // _HOP
    window = np.hamming(_FRAME).astype(np.float32)
    power = np.empty((count, _FFT // 2 + 1), dtype=np.float64)
    energy = np.empty(count, dtype=np.float64)
    for index in range(count):
        start = index * _HOP
        frame = emphasized[start : start + _FRAME] * window
        energy[index] = float(np.dot(frame, frame))
        spectrum = np.fft.rfft(frame, n=_FFT)
        power[index] = (spectrum.real**2 + spectrum.imag**2) / _FFT
    keep = energy >= max(float(energy.max()) * 0.12, 1e-8)
    if int(keep.sum()) < _MIN_FRAMES:
        raise ValueError("Скажите фразу подольше")
    mel = np.maximum(_mel_bank() @ power[keep].T, 1e-10)
    mfcc = _dct(np.log(mel))[:_MFCC].T[:, 1:]
    delta = np.diff(mfcc, axis=0, prepend=mfcc[:1])
    vector = np.concatenate([mfcc.mean(0), mfcc.std(0), delta.mean(0), delta.std(0)])
    norm = float(np.linalg.norm(vector))
    if norm < 1e-8:
        raise ValueError("Скажите фразу подольше")
    return vector / norm


def _ecapa_vector(pcm: bytes, sample_rate: int) -> np.ndarray:
    from core.voice.pcm import pcm_to_wav, resample_pcm

    if sample_rate != _RATE:
        pcm = resample_pcm(pcm, sample_rate, _RATE)
    if len(pcm) < _RATE:
        raise ValueError("Скажите фразу подольше")
    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        Path(path).write_bytes(pcm_to_wav(pcm, _RATE))
        proc = subprocess.run(
            [sys.executable, "-m", "core.voice.speaker_proc", path],
            capture_output=True,
            timeout=30,
            env=os.environ.copy(),
            check=False,
        )
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise ValueError(detail[-1] if detail else "Скажите фразу подольше")
    vector = np.asarray(json.loads(proc.stdout.decode("utf-8")), dtype=np.float64)
    norm = float(np.linalg.norm(vector))
    if vector.size != 192 or norm < 1e-8:
        raise ValueError("Скажите фразу подольше")
    return vector / norm


def voice_vector(pcm: bytes, sample_rate: int) -> np.ndarray:
    """Unit vector for one utterance. Too little speech raises ValueError."""
    if _active_kind() == "ecapa":
        return _ecapa_vector(pcm, sample_rate)
    return _spectral_vector(pcm, sample_rate)


def same_voice(
    saved: np.ndarray, current: np.ndarray, *, threshold: float = _SPECTRAL_THRESHOLD
) -> bool:
    """True when two unit vectors are the same speaker."""
    if saved.shape != current.shape:
        return False
    return float(np.dot(saved, current)) >= threshold


def _threshold(kind: str) -> float:
    return _ECAPA_THRESHOLD if kind == "ecapa" else _SPECTRAL_THRESHOLD


def _print_path(profile: str) -> Path:
    from core.profile.names import profile_dir_for_name

    name = (profile or "default").strip() or "default"
    return profile_dir_for_name(name) / "voice_print.json"


def _load(profile: str) -> np.ndarray | None:
    path = _print_path(profile)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    kind = payload.get("kind") or "spectral"
    if kind != _active_kind():
        return None
    raw = payload.get("vector")
    if not isinstance(raw, list) or len(raw) < 8:
        return None
    vector = np.asarray(raw, dtype=np.float64)
    norm = float(np.linalg.norm(vector))
    if norm < 1e-8:
        return None
    return vector / norm


def _save(profile: str, vector: np.ndarray) -> None:
    path = _print_path(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "kind": _active_kind(),
        "vector": [round(float(item), 6) for item in vector],
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


class SpeakerLock:
    """The one voice allowed to command this profile."""

    def __init__(self, profile: str) -> None:
        self.profile = profile or "default"
        self._stamp: int | None = None
        self._saved: np.ndarray | None = None
        self._known = False

    def _vector(self) -> np.ndarray | None:
        path = _print_path(self.profile)
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            self._stamp = None
            self._saved = None
            self._known = True
            return None
        if self._known and self._stamp == stamp:
            return self._saved
        self._stamp = stamp
        self._saved = _load(self.profile)
        self._known = True
        return self._saved

    def enrolled(self) -> bool:
        return self._vector() is not None

    def accepts(self, pcm: bytes, sample_rate: int) -> bool:
        """A profile with no saved voice still accepts the caller."""
        saved = self._vector()
        if saved is None:
            return True
        try:
            current = voice_vector(pcm, sample_rate)
        except (ValueError, OSError, json.JSONDecodeError, subprocess.SubprocessError):
            return False
        return same_voice(saved, current, threshold=_threshold(_active_kind()))

    def remember(self, clips: list[tuple[bytes, int]]) -> None:
        """Replace the saved voice with several spoken phrases."""
        if len(clips) < _PHRASE_COUNT:
            raise ValueError("Скажите все четыре фразы")
        vectors = []
        for pcm, sample_rate in clips[:8]:
            if sample_rate <= 0 or len(pcm) < int(sample_rate * 2 * _REMEMBER_SECONDS):
                raise ValueError("Скажите фразу подольше")
            vectors.append(voice_vector(pcm, sample_rate))
        mean = np.mean(np.stack(vectors), axis=0)
        norm = float(np.linalg.norm(mean))
        if norm < 1e-8:
            raise ValueError("Скажите фразу подольше")
        _save(self.profile, mean / norm)
        self._known = False
