"""Audio devices, playback, recording and WAV I/O.

Recording is only ever started explicitly by a training request; this module
never opens a stream at import time.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np
import sounddevice as sd
import soundfile as sf


# --------------------------------------------------------------------------- devices
def list_devices() -> list[dict]:
    out = []
    for idx, dev in enumerate(sd.query_devices()):
        out.append({
            "index": idx,
            "name": dev["name"],
            "hostapi": sd.query_hostapis(dev["hostapi"])["name"],
            "max_input_channels": dev["max_input_channels"],
            "max_output_channels": dev["max_output_channels"],
            "default_samplerate": dev["default_samplerate"],
        })
    return out


def default_devices() -> dict:
    din, dout = sd.default.device
    return {"input": din, "output": dout, "devices": list_devices()}


def _resolve(kind: str, device: int | None) -> int | None:
    if device is not None:
        return device
    din, dout = sd.default.device
    return din if kind == "input" else dout


# --------------------------------------------------------------------------- file I/O
def load_audio(path: str | Path, target_sr: int | None = None) -> tuple[np.ndarray, int]:
    """Load a WAV/FLAC/OGG file as mono float32, optionally resampled."""
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if target_sr and sr != target_sr:
        mono = resample(mono, sr, target_sr)
        sr = target_sr
    return mono.astype(np.float32), int(sr)


def save_audio(path: str | Path, samples: np.ndarray, sr: int) -> Path:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(p), np.asarray(samples, dtype=np.float32), sr)
    return p


def resample(samples: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    if sr_in == sr_out:
        return samples
    from scipy.signal import resample_poly
    g = math.gcd(sr_in, sr_out)
    return resample_poly(samples, sr_out // g, sr_in // g).astype(np.float32)


# --------------------------------------------------------------------------- playback
def play_audio(path: str | Path, device: int | None = None, blocking: bool = True) -> None:
    samples, sr = load_audio(path)
    sd.play(samples, sr, device=_resolve("output", device), blocking=blocking)


def stop_playback() -> None:
    sd.stop()


# --------------------------------------------------------------------------- recording
@dataclass
class Recording:
    path: Path
    seconds: float
    sample_rate: int
    peak_dbfs: float
    rms_dbfs: float
    speech_seconds: float
    trimmed_seconds: float


def _dbfs(x: np.ndarray) -> float:
    rms = float(np.sqrt(np.mean(np.square(x)) + 1e-12))
    return 20.0 * math.log10(max(rms, 1e-12))


def trim_silence(samples: np.ndarray, sr: int, threshold_dbfs: float = -45.0,
                 keep: float = 0.2) -> np.ndarray:
    frame = max(1, int(0.02 * sr))
    n = len(samples) // frame
    if n == 0:
        return samples
    frames = samples[: n * frame].reshape(n, frame)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(np.maximum(rms, 1e-12))
    voiced = np.where(db > threshold_dbfs)[0]
    if len(voiced) == 0:
        return np.zeros(0, dtype=np.float32)
    a = max(0, int(voiced[0] * frame - keep * sr))
    b = min(len(samples), int((voiced[-1] + 1) * frame + keep * sr))
    return samples[a:b]


def record_audio(
    out_path: str | Path,
    seconds: float = 20.0,
    sr: int = 16000,
    channels: int = 1,
    device: int | None = None,
    countdown: int = 3,
    silence_stop: bool = True,
    silence_threshold_dbfs: float = -45.0,
    silence_min_seconds: float = 1.2,
    on_status: Callable[[str], None] | None = None,
    max_seconds: float | None = None,
) -> Recording:
    """Record from the microphone with an explicit countdown.

    Stops after ``seconds``, or earlier when ``silence_stop`` is enabled and the
    input has been silent for ``silence_min_seconds`` after some speech.
    """
    say = on_status or (lambda msg: None)
    dev = _resolve("input", device)
    info = sd.query_devices(dev)
    rate = int(info["default_samplerate"]) if sr is None else sr
    for i in range(countdown, 0, -1):
        say(f"倒计时 {i}...")
        time.sleep(1)
    say("开始录音，请说话。")
    block = int(0.05 * rate)
    frames: list[np.ndarray] = []
    spoken = 0.0
    silent = 0.0
    started = time.time()
    limit = max_seconds or seconds
    with sd.InputStream(samplerate=rate, channels=channels, dtype="float32", device=dev) as stream:
        while time.time() - started < limit:
            data, _ = stream.read(block)
            mono = data.mean(axis=1) if data.ndim > 1 else data[:, 0]
            frames.append(mono.copy())
            if _dbfs(mono) > silence_threshold_dbfs:
                spoken += block / rate
                silent = 0.0
            else:
                silent += block / rate
                if silence_stop and spoken > 1.0 and silent >= silence_min_seconds:
                    break
    say("录音结束。")
    samples = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
    trimmed = trim_silence(samples, rate, silence_threshold_dbfs)
    p = save_audio(out_path, samples, rate)
    return Recording(
        path=p,
        seconds=round(len(samples) / rate, 2),
        sample_rate=rate,
        peak_dbfs=round(_dbfs(samples), 2),
        rms_dbfs=round(_dbfs(samples), 2),
        speech_seconds=round(spoken, 2),
        trimmed_seconds=round(len(trimmed) / rate, 2),
    )


# --------------------------------------------------------------------------- echo / leak
def reference_leak_score(reference: np.ndarray, recorded: np.ndarray,
                         sr: int, max_lag_seconds: float = 1.0) -> dict:
    """Estimate whether the reference audio leaked into the recording.

    Compares short-term energy envelopes with normalized cross-correlation.
    High correlation means the microphone probably captured the loudspeaker.
    """
    def envelope(x: np.ndarray) -> np.ndarray:
        frame = max(1, int(0.02 * sr))
        n = len(x) // frame
        if n == 0:
            return np.zeros(1)
        e = np.sqrt(np.mean(x[: n * frame].reshape(n, frame) ** 2, axis=1) + 1e-12)
        e = e - e.mean()
        return e / (np.linalg.norm(e) + 1e-9)

    a, b = envelope(reference), envelope(recorded)
    max_lag = int(max_lag_seconds / 0.02)
    if len(a) < 3 or len(b) < 3:
        return {"correlation": 0.0, "lag_seconds": 0.0, "leak_suspected": False,
                "assessed": False, "reason": "audio too short"}
    best, best_lag = -1.0, 0
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            n = min(len(a), len(b) - lag)
            x, y = a[:n], b[lag: lag + n]
        else:
            n = min(len(a) + lag, len(b))
            x, y = a[-lag: -lag + n], b[:n]
        if n < 3:
            continue
        c = float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-9))
        if c > best:
            best, best_lag = c, lag
    return {
        "correlation": round(best, 3),
        "lag_seconds": round(best_lag * 0.02, 2),
        "leak_suspected": best >= 0.6,
        "assessed": True,
    }
