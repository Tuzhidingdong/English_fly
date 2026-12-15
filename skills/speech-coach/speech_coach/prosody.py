"""Prosody analysis with Parselmouth (Praat's library, Python API only).

What is measured: F0 in semitones relative to the speaker's own median,
intensity, syllable/word durations, pauses, speech rate and rhythm (nPVI).
Speaker range is normalised away, so a lower voice is never penalised just
for being lower, and loudness alone is never treated as correct stress.

No emotion or attitude label is produced here: without a validated local
model those dimensions stay NOT_ASSESSED in the report.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import parselmouth


def hz_to_semitones(f0: np.ndarray, reference: float | None = None) -> np.ndarray:
    voiced = f0[np.isfinite(f0) & (f0 > 0)]
    if reference:
        ref = float(reference)
    elif len(voiced):
        ref = float(np.median(voiced))
    else:
        ref = 100.0
    out = np.full_like(f0, np.nan, dtype=float)
    mask = f0 > 0
    out[mask] = 12.0 * np.log2(f0[mask] / ref)
    return out


def _robust_range(values: np.ndarray) -> float:
    v = values[np.isfinite(values)]
    if len(v) < 3:
        return 0.0
    return float(np.percentile(v, 90) - np.percentile(v, 10))


@dataclass
class Prosody:
    duration: float
    f0_semitones: np.ndarray
    f0_times: np.ndarray
    intensity_db: np.ndarray
    intensity_times: np.ndarray
    pauses: list[dict] = field(default_factory=list)
    speech_segments: list[dict] = field(default_factory=list)

    # ------------------------------------------------------------------ stats
    def pitch_stats(self) -> dict:
        voiced = self.f0_semitones[np.isfinite(self.f0_semitones)]
        return {
            "voiced_ratio": round(float(len(voiced) / max(1, len(self.f0_semitones))), 3),
            "median_st": round(float(np.median(voiced)), 2) if len(voiced) else None,
            "range_st_p10_p90": round(_robust_range(self.f0_semitones), 2),
            "std_st": round(float(np.std(voiced)), 2) if len(voiced) else None,
            "min_st": round(float(np.min(voiced)), 2) if len(voiced) else None,
            "max_st": round(float(np.max(voiced)), 2) if len(voiced) else None,
        }

    def intensity_stats(self) -> dict:
        v = self.intensity_db[np.isfinite(self.intensity_db)]
        return {
            "mean_db": round(float(np.mean(v)), 1) if len(v) else None,
            "range_db_p10_p90": round(float(np.percentile(v, 90) - np.percentile(v, 10)), 1) if len(v) else None,
        }

    def pause_stats(self) -> dict:
        internal = [p for p in self.pauses if p["position"] == "internal"]
        return {
            "count": len(self.pauses),
            "internal_count": len(internal),
            "total_seconds": round(sum(p["duration"] for p in self.pauses), 2),
            "internal_seconds": round(sum(p["duration"] for p in internal), 2),
            "longest_seconds": round(max([p["duration"] for p in self.pauses], default=0.0), 2),
        }

    def value_at(self, t: float, kind: str = "f0") -> float:
        if kind == "f0":
            xs, ys = self.f0_times, self.f0_semitones
        else:
            xs, ys = self.intensity_times, self.intensity_db
        if len(xs) == 0:
            return float("nan")
        i = int(np.clip(np.searchsorted(xs, t), 0, len(xs) - 1))
        return float(ys[i])

    def series(self, start: float, end: float, kind: str = "f0") -> np.ndarray:
        xs, ys = (self.f0_times, self.f0_semitones) if kind == "f0" else (self.intensity_times, self.intensity_db)
        mask = (xs >= start) & (xs <= end)
        return ys[mask]


def analyze(path: str | Path) -> Prosody:
    sound = parselmouth.Sound(str(path))
    duration = float(sound.duration)
    pitch = sound.to_pitch_ac(
        time_step=0.01, pitch_floor=75.0, pitch_ceiling=500.0,
        very_accurate=True, silence_threshold=0.03, voicing_threshold=0.45,
    )
    f0 = np.asarray(pitch.selected_array["frequency"], dtype=float)
    f0[f0 <= 0] = np.nan
    f0_st = hz_to_semitones(np.nan_to_num(f0, nan=0.0))
    f0_st[~np.isfinite(f0)] = np.nan
    f0_times = np.asarray(pitch.xs(), dtype=float)

    intensity = sound.to_intensity(minimum_pitch=75.0, time_step=0.01)
    int_db = np.asarray(intensity.values[0], dtype=float)
    int_times = np.asarray(intensity.xs(), dtype=float)
    finite = int_db[np.isfinite(int_db)]
    speech_floor = (float(np.percentile(finite, 90)) - 25.0) if len(finite) else -60.0

    pauses, segments = _segments(int_times, int_db, speech_floor, duration)
    return Prosody(duration=duration, f0_semitones=f0_st, f0_times=f0_times,
                   intensity_db=int_db, intensity_times=int_times,
                   pauses=pauses, speech_segments=segments)


def _segments(times: np.ndarray, values: np.ndarray, floor: float, duration: float,
              min_pause: float = 0.20) -> tuple[list[dict], list[dict]]:
    active = np.isfinite(values) & (values > floor)
    pauses, segments = [], []
    i = 0
    n = len(active)
    while i < n:
        j = i
        while j < n and active[j] == active[i]:
            j += 1
        start, end = float(times[i]), float(times[min(j, n - 1)])
        dur = max(0.0, end - start)
        if active[i]:
            segments.append({"start": round(start, 2), "end": round(end, 2), "duration": round(dur, 2)})
        elif dur >= min_pause:
            position = "leading" if start < 0.02 else ("trailing" if end > duration - 0.05 else "internal")
            pauses.append({"start": round(start, 2), "end": round(end, 2),
                           "duration": round(dur, 2), "position": position})
        i = j
    return pauses, segments


# --------------------------------------------------------------------------- word / syllable
def word_features(pros: Prosody, aligned_words: list[dict]) -> list[dict]:
    out = []
    for w in aligned_words:
        a, b = w["start"], w["end"]
        f0 = pros.series(a, b, "f0")
        f0v = f0[np.isfinite(f0)]
        inten = pros.series(a, b, "intensity")
        inten = inten[np.isfinite(inten)]
        out.append({
            "text": w["text"],
            "start": a,
            "end": b,
            "duration": round(b - a, 3),
            "f0_mean_st": round(float(np.mean(f0v)), 2) if len(f0v) else None,
            "f0_range_st": round(_robust_range(f0), 2) if len(f0v) >= 3 else 0.0,
            "intensity_mean_db": round(float(np.mean(inten)), 1) if len(inten) else None,
        })
    return out


def syllable_features(pros: Prosody, pronunciation_words: list[dict]) -> list[dict]:
    """Prominence of every syllable, from duration + F0 excursion + intensity.

    Each cue is z-scored *within this recording*, so microphone gain and the
    speaker's register do not decide the result; loudness alone cannot make a
    syllable count as stressed.
    """
    raw = []
    for w in pronunciation_words:
        for s in w.get("syllables", []):
            a, b = float(s["start"]), float(s["end"])
            f0 = pros.series(a, b, "f0")
            f0v = f0[np.isfinite(f0)]
            inten = pros.series(a, b, "intensity")
            inten = inten[np.isfinite(inten)]
            raw.append({
                "word": w["text"],
                "start": round(a, 3),
                "end": round(b, 3),
                "duration": round(b - a, 3),
                "f0_excursion": round(_robust_range(f0), 2),
                "intensity": round(float(np.mean(inten)), 1) if len(inten) else 0.0,
                "stress_expected": s.get("stress_expected"),
            })
    if not raw:
        return []
    def z(key: str, invert: bool = False) -> np.ndarray:
        v = np.array([r[key] for r in raw], dtype=float)
        sd = v.std() or 1.0
        zz = (v - v.mean()) / sd
        return -zz if invert else zz
    # longer, wider pitch movement and louder all contribute positively
    z_dur, z_f0, z_int = z("duration"), z("f0_excursion"), z("intensity")
    for i, r in enumerate(raw):
        prom = float(np.mean([z_dur[i], z_f0[i], z_int[i]]))
        r["prominence_z"] = round(prom, 2)
        r["is_primary_expected"] = r["stress_expected"] in (1, 2)
    return raw


def stress_contrast(syllables: list[dict]) -> dict:
    """Within each word: prominence of expected-stressed vs other syllables."""
    by_word: dict[str, list[dict]] = {}
    for s in syllables:
        by_word.setdefault(s["word"], []).append(s)
    contrasts, wrong = [], []
    for word, syls in by_word.items():
        stressed = [s["prominence_z"] for s in syls if s["is_primary_expected"]]
        other = [s["prominence_z"] for s in syls if not s["is_primary_expected"]]
        if not stressed or not other:
            continue
        c = float(np.mean(stressed) - np.mean(other))
        contrasts.append(c)
        if c <= 0:
            wrong.append({"word": word, "contrast": round(c, 2)})
    return {
        "mean_contrast": round(float(np.mean(contrasts)), 2) if contrasts else None,
        "words_checked": len(contrasts),
        "words_without_positive_contrast": wrong[:15],
    }


# --------------------------------------------------------------------------- contour
def contour_array(pros: Prosody, start: float, end: float, points: int = 20) -> np.ndarray:
    f0 = pros.series(start, end, "f0")
    if len(f0) < 3:
        return np.full(points, np.nan)
    grid = np.linspace(0, len(f0) - 1, points)
    idx = np.arange(len(f0))
    valid = np.isfinite(f0)
    if valid.sum() < 3:
        return np.full(points, np.nan)
    return np.interp(grid, idx[valid], f0[valid])


def contour_similarity(ref: np.ndarray, user: np.ndarray) -> dict:
    both = np.isfinite(ref) & np.isfinite(user)
    if both.sum() < 4:
        return {"assessed": False, "correlation": None, "rmse_st": None}
    a, b = ref[both], user[both]
    if a.std() < 1e-6 or b.std() < 1e-6:
        return {"assessed": False, "correlation": None, "rmse_st": None,
                "reason": "flat contour"}
    r = float(np.corrcoef(a, b)[0, 1])
    rmse = float(np.sqrt(np.mean((a - b) ** 2)))
    return {"assessed": True, "correlation": round(r, 3), "rmse_st": round(rmse, 2)}


def final_slope(pros: Prosody, start: float, end: float) -> dict:
    """F0 slope over the last voiced 300 ms of a span, in semitones/second."""
    f0 = pros.series(start, end, "f0")
    times = pros.f0_times[(pros.f0_times >= start) & (pros.f0_times <= end)]
    mask = np.isfinite(f0) & (f0 > 0)
    if mask.sum() < 3:
        return {"assessed": False, "direction": None, "slope_st_per_s": None}
    f0, times = f0[mask], times[mask]
    cutoff = times[-1] - 0.30
    sel = times >= cutoff
    if sel.sum() < 3:
        sel = np.ones(len(times), dtype=bool)
    slope = float(np.polyfit(times[sel] - times[sel][0], f0[sel], 1)[0])
    direction = "falling" if slope < -2 else ("rising" if slope > 2 else "flat")
    return {"assessed": True, "direction": direction, "slope_st_per_s": round(slope, 1)}


def rhythm_npvi(durations: list[float]) -> float | None:
    d = [x for x in durations if x > 0]
    if len(d) < 3:
        return None
    vals = []
    for a, b in zip(d, d[1:]):
        vals.append(abs(a - b) / ((a + b) / 2))
    return round(100 * float(np.mean(vals)), 1)


def speech_rate(pros: Prosody, word_count: int, syllable_count: int) -> dict:
    speech_time = sum(s["duration"] for s in pros.speech_segments) or pros.duration
    pause_time = sum(p["duration"] for p in pros.pauses if p["position"] == "internal")
    articulation = max(speech_time - pause_time, 0.1)
    return {
        "words_per_min": round(word_count / pros.duration * 60, 1) if pros.duration else None,
        "articulation_words_per_min": round(word_count / articulation * 60, 1),
        "syllables_per_min": round(syllable_count / pros.duration * 60, 1) if pros.duration else None,
        "articulation_syllables_per_min": round(syllable_count / articulation * 60, 1),
        "pause_ratio": round(pause_time / pros.duration, 3) if pros.duration else None,
    }
