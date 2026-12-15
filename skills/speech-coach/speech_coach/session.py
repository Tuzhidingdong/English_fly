"""SpeechCoach: the single backend API used by the six English skills."""
from __future__ import annotations

import hashlib
import json
import platform
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from . import alignment, assessment, audio_io, pronunciation, prosody, reference_compare, report
from .config import CoachConfig


def _slug(text: str, limit: int = 32) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text.lower())[:5]
    return "-".join(words)[:limit] or "material"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


class SpeechCoach:
    def __init__(self, config: CoachConfig | None = None):
        self.cfg = config or CoachConfig.load()
        self.cfg.ensure_dirs()

    # ------------------------------------------------------------------ setup
    def doctor(self) -> dict:
        import importlib.metadata as md
        packages = {}
        for name in ("numpy", "scipy", "soundfile", "sounddevice", "praat-parselmouth", "pronunciada", "onnxruntime"):
            try:
                packages[name] = md.version(name)
            except md.PackageNotFoundError:
                packages[name] = None
        model_dir = Path(self.cfg.pronunciada_cache())
        model_bytes = sum(p.stat().st_size for p in model_dir.rglob("*") if p.is_file()) if model_dir.exists() else 0
        checks = []
        checks.append(("python", sys.version.split()[0], True))
        for name, ver in packages.items():
            checks.append((name, ver or "MISSING", ver is not None))
        devices = audio_io.default_devices()
        has_in = devices["input"] is not None
        has_out = devices["output"] is not None
        checks.append(("microphone", f"device {devices['input']}", has_in))
        checks.append(("speaker", f"device {devices['output']}", has_out))
        checks.append(("pronunciada model cache", f"{model_bytes/1e6:.1f} MB", model_bytes > 0))
        checks.append(("recordings dir", str(self.cfg.recordings_dir), self.cfg.recordings_dir.exists()))
        checks.append(("sessions dir", str(self.cfg.sessions_dir), self.cfg.sessions_dir.exists()))
        return {
            "ok": all(ok for _, _, ok in checks),
            "platform": platform.platform(),
            "checks": [{"name": n, "value": v, "ok": ok} for n, v, ok in checks],
            "devices": {"input": devices["input"], "output": devices["output"]},
            "paths": {
                "project_root": str(self.cfg.project_root),
                "models": str(self.cfg.models_dir),
                "recordings": str(self.cfg.recordings_dir),
                "sessions": str(self.cfg.sessions_dir),
            },
        }

    def list_devices(self) -> dict:
        return audio_io.default_devices()

    # ------------------------------------------------------------------ primitives
    def play_reference(self, reference_audio: str | Path, blocking: bool = True) -> dict:
        ref = Path(reference_audio)
        if not ref.exists():
            raise FileNotFoundError(f"参考音频不存在: {ref}")
        audio_io.play_audio(ref, self.cfg.output_device, blocking=blocking)
        return {"played": str(ref), "blocking": blocking}

    def record(self, out_path: str | Path | None = None, seconds: float = 20.0,
               countdown: int | None = None, silence_stop: bool = True,
               on_status=None) -> dict:
        out = Path(out_path) if out_path else self.cfg.recordings_dir / f"record-{self._stamp()}.wav"
        rec = audio_io.record_audio(
            out, seconds=seconds, sr=self.cfg.sample_rate, channels=self.cfg.channels,
            device=self.cfg.input_device,
            countdown=self.cfg.countdown_seconds if countdown is None else countdown,
            silence_stop=silence_stop,
            silence_threshold_dbfs=self.cfg.silence_threshold_dbfs,
            silence_min_seconds=self.cfg.silence_min_seconds,
            on_status=on_status,
        )
        meta = rec.__dict__.copy()
        meta["path"] = str(rec.path)
        return meta

    def align(self, audio: str | Path, text: str) -> dict:
        return pronunciation.align(audio, text, self.cfg)

    def assess_pronunciation(self, audio: str | Path, text: str) -> dict:
        return pronunciation.assess(audio, text, self.cfg)

    def assess_prosody(self, audio: str | Path) -> dict:
        p = prosody.analyze(audio)
        return {"duration": round(p.duration, 2), "pitch": p.pitch_stats(),
                "intensity": p.intensity_stats(), "pauses": p.pause_stats()}

    def compare_reference(self, reference_audio: str | Path, user_audio: str | Path,
                          text: str, pronunciation_words: list[dict] | None = None) -> dict:
        return reference_compare.compare(reference_audio, user_audio, text, self.cfg,
                                         pronunciation_words=pronunciation_words)

    def generate_report(self, result: dict, tracking: dict | None = None) -> dict:
        return {"markdown": report.to_markdown(result, tracking), "json": result}

    # ------------------------------------------------------------------ full loop
    def record_and_assess(
        self,
        reference_audio: str | Path,
        reference_text: str,
        mode: str = "shadowing",
        level: str = "B2",
        seconds: float | None = None,
        countdown: int | None = None,
        on_status=None,
        save: bool = True,
    ) -> dict:
        say = on_status or (lambda msg: print(msg, flush=True))
        if mode not in ("shadowing", "imitation"):
            raise ValueError("mode 必须是 shadowing 或 imitation")
        ref = Path(reference_audio)
        if not ref.exists():
            raise FileNotFoundError(f"参考音频不存在: {ref}")
        if not reference_text.strip():
            raise ValueError("reference_text 不能为空")

        ref_samples, ref_sr = audio_io.load_audio(ref)
        ref_duration = len(ref_samples) / ref_sr
        say(f"参考音频：{ref.name}（{ref_duration:.1f} 秒）")

        user_path = self.cfg.recordings_dir / f"{_slug(reference_text)}-{mode}-{self._stamp()}.wav"
        play_offset = 0.0

        if mode == "imitation":
            say("先播放参考音频...")
            audio_io.play_audio(ref, self.cfg.output_device, blocking=True)
            time.sleep(0.4)
            rec = audio_io.record_audio(
                user_path,
                seconds=seconds or max(10.0, ref_duration * 1.6 + 3),
                sr=self.cfg.sample_rate, channels=self.cfg.channels,
                device=self.cfg.input_device,
                countdown=self.cfg.countdown_seconds if countdown is None else countdown,
                silence_stop=True,
                silence_threshold_dbfs=self.cfg.silence_threshold_dbfs,
                silence_min_seconds=self.cfg.silence_min_seconds,
                on_status=say,
            )
            echo = {"assessed": False, "reason": "imitation 模式先播放后录音，不存在同步泄漏", "leak_suspected": False}
        else:
            say("同步影子跟读：建议戴耳机。倒计时后播放并录音。")
            for i in range((self.cfg.countdown_seconds if countdown is None else countdown), 0, -1):
                say(f"倒计时 {i}...")
                time.sleep(1)
            rec = self._record_while_playing(ref, user_path, ref_duration, seconds, say)
            recorded, rec_sr = audio_io.load_audio(rec.path)
            ref_at_rec, _ = audio_io.load_audio(ref, target_sr=rec_sr)
            echo = audio_io.reference_leak_score(ref_at_rec, recorded, rec_sr,
                                                 max_lag_seconds=1.0)
            say(f"泄漏检查：相关 {echo['correlation']}，"
                f"{'疑似参考音频进入麦克风，发音分将不输出' if echo['leak_suspected'] else '未发现明显泄漏'}")

        rec_meta = {
            "path": str(rec.path),
            "seconds": rec.seconds,
            "speech_seconds": rec.speech_seconds,
            "trimmed_seconds": rec.trimmed_seconds,
            "sample_rate": rec.sample_rate,
            "rms_dbfs": rec.rms_dbfs,
            "peak_dbfs": rec.peak_dbfs,
        }
        if rec.rms_dbfs < -55:
            return {"ok": False, "error": "录音几乎是静音，未进行评估。",
                    "recording": rec_meta, "echo_check": echo}

        say("正在做发音与对齐分析...")
        pron = pronunciation.assess(rec.path, reference_text, self.cfg)
        say("正在做韵律对照...")
        comparison = reference_compare.compare(ref, rec.path, reference_text, self.cfg,
                                                pronunciation_words=pron["words"])
        material_hash = hashlib.sha256(
            (_sha256_text(reference_text) + _sha256_file(ref)).encode()
        ).hexdigest()[:16]
        material = {
            "name": _slug(reference_text, 60),
            "reference_audio": str(ref),
            "reference_duration": round(ref_duration, 2),
            "mode": mode,
            "material_hash": material_hash,
            "echo_check": echo,
        }
        result = assessment.assess(
            pron, comparison, level=level, recording=rec_meta, material=material,
            suppress_pronunciation=echo.get("leak_suspected", False),
            suppression_reason=("参考音频疑似泄漏进录音，发音分不可信；请戴耳机重录"
                                if echo.get("leak_suspected") else None),
        )
        result["ok"] = True

        tracking = self._tracking(result) if save else None
        if save:
            self._save_session(result, reference_text)
        rep = self.generate_report(result, tracking)
        result["report_markdown"] = rep["markdown"]
        result["tracking"] = tracking
        return result

    # ------------------------------------------------------------------ internals
    def _record_while_playing(self, ref: Path, out: Path, ref_duration: float,
                              seconds: float | None, say) -> audio_io.Recording:
        import sounddevice as sd
        total = seconds or (ref_duration + 2.0)
        rate = self.cfg.sample_rate
        block = int(0.05 * rate)
        frames = []
        say("开始录音，请跟读。")
        ref_at_rate, _ = audio_io.load_audio(ref, target_sr=rate)
        started = time.time()
        with sd.InputStream(samplerate=rate, channels=self.cfg.channels, dtype="float32",
                            device=self.cfg.input_device) as stream:
            sd.play(ref_at_rate, rate, device=self.cfg.output_device, blocking=False)
            while time.time() - started < total:
                data, _ = stream.read(block)
                mono = data.mean(axis=1) if data.ndim > 1 else data[:, 0]
                frames.append(mono.copy())
            sd.stop()
        say("录音结束。")
        samples = np.concatenate(frames) if frames else np.zeros(0, dtype=np.float32)
        trimmed = audio_io.trim_silence(samples, rate, self.cfg.silence_threshold_dbfs)
        p = audio_io.save_audio(out, samples, rate)
        return audio_io.Recording(
            path=p, seconds=round(len(samples) / rate, 2), sample_rate=rate,
            peak_dbfs=round(audio_io._dbfs(samples), 2),
            rms_dbfs=round(audio_io._dbfs(samples), 2),
            speech_seconds=round(len(trimmed) / rate, 2),
            trimmed_seconds=round(len(trimmed) / rate, 2),
        )

    def _stamp(self) -> str:
        return datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]

    def _index_path(self) -> Path:
        return self.cfg.sessions_dir / "index.json"

    def _load_index(self) -> list[dict]:
        p = self._index_path()
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def _save_session(self, result: dict, reference_text: str) -> None:
        stamp = self._stamp()
        session_id = f"{stamp}-{result['material']['material_hash']}"
        result["session_id"] = session_id
        path = self.cfg.sessions_dir / f"{session_id}.json"
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        index = self._load_index()
        c = result["components"]
        index.append({
            "session_id": session_id,
            "file": str(path),
            "created_at": result["assessed_at"],
            "level": result["level"],
            "mode": result["material"]["mode"],
            "material_hash": result["material"]["material_hash"],
            "material_name": result["material"]["name"],
            "reference_audio": result["material"]["reference_audio"],
            "recording": result["recording"]["path"],
            "sample_rate": result["recording"]["sample_rate"],
            "overall": result["overall"]["score_0_100"],
            "pronunciation": c["pronunciation"].get("score_0_100"),
            "phoneme_accuracy": c["phoneme_accuracy"].get("score_0_100"),
            "word_stress": c["word_stress"].get("score_0_100"),
            "pitch_contour": c["pitch_contour"].get("score_0_100"),
            "intonation": c["intonation"].get("score_0_100"),
            "rhythm": c["rhythm"].get("score_0_100"),
            "rate": c["rate"].get("score_0_100"),
            "pause": c["pause"].get("score_0_100"),
        })
        self._index_path().write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")

    def _tracking(self, result: dict) -> dict:
        index = self._load_index()
        prev = [x for x in index
                if x["material_hash"] == result["material"]["material_hash"]
                and x["mode"] == result["material"]["mode"]
                and x["level"] == result["level"]]
        if not prev:
            return {"comparable": True, "baseline": True, "lines": ["首次记录，作为后续对比基线。"]}
        last = prev[-1]
        if last.get("sample_rate") != result["recording"]["sample_rate"]:
            return {"comparable": False, "baseline": False, "lines": [],
                    "not_comparable": "采样率不同，指标不可比"}
        c = result["components"]
        now = {
            "pronunciation": c["pronunciation"].get("score_0_100"),
            "phoneme_accuracy": c["phoneme_accuracy"].get("score_0_100"),
            "word_stress": c["word_stress"].get("score_0_100"),
            "pitch_contour": c["pitch_contour"].get("score_0_100"),
            "intonation": c["intonation"].get("score_0_100"),
            "rhythm": c["rhythm"].get("score_0_100"),
            "rate": c["rate"].get("score_0_100"),
            "pause": c["pause"].get("score_0_100"),
        }
        lines = []
        for key, label in [("pronunciation", "整句发音"), ("phoneme_accuracy", "音素"),
                           ("word_stress", "词重音"), ("pitch_contour", "音高走势"),
                           ("intonation", "句调"), ("rhythm", "节奏"),
                           ("rate", "语速"), ("pause", "停顿")]:
            before, after = last.get(key), now.get(key)
            if before is None or after is None:
                lines.append(f"{label}：不可比（{before} → {after}）")
                continue
            delta = after - before
            arrow = "↑" if delta > 0.5 else ("↓" if delta < -0.5 else "→")
            lines.append(f"{label}：{before} → {after}（{delta:+.1f}）{arrow}")
        return {"comparable": True, "baseline": False, "previous_session": last["session_id"],
                "lines": lines}

    # ------------------------------------------------------------------ history
    def history(self, material_hash: str | None = None, limit: int = 10) -> list[dict]:
        rows = self._load_index()
        if material_hash:
            rows = [r for r in rows if r["material_hash"] == material_hash]
        return rows[-limit:]

    def compare_sessions(self, session_a: str, session_b: str) -> dict:
        index = {r["session_id"]: r for r in self._load_index()}
        if session_a not in index or session_b not in index:
            raise KeyError("session id 不存在")
        a, b = index[session_a], index[session_b]
        if a["material_hash"] != b["material_hash"] or a["mode"] != b["mode"]:
            return {"comparable": False,
                    "reason": "材料或模式不同，不能比较"}
        if a.get("sample_rate") != b.get("sample_rate"):
            return {"comparable": False, "reason": "采样率不同，不能比较"}
        keys = ["overall", "pronunciation", "phoneme_accuracy", "word_stress",
                "pitch_contour", "intonation", "rhythm", "rate", "pause"]
        return {
            "comparable": True,
            "a": {k: a.get(k) for k in keys},
            "b": {k: b.get(k) for k in keys},
            "delta": {k: (round(b[k] - a[k], 1) if b.get(k) is not None and a.get(k) is not None else None)
                      for k in keys},
        }
