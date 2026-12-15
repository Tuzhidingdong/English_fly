"""Pronunciation and word/sound alignment backed by Pronunciada.

Pronunciada is an on-device pronunciation *scorer*: it needs the transcript,
and it reports per-sound, per-word and per-sentence confidence plus optional
word-stress confidence. It is not an intonation analyser; prosody lives in
``prosody.py``.

Model files are cached under ``.speech-coach/models/pronunciada`` via the
``PRONUNCIADA_CACHE`` environment variable, so the first run downloads once
and later runs work offline.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import CoachConfig

_SCORER = None


def _prepare_env(cfg: CoachConfig) -> None:
    os.environ.setdefault("PRONUNCIADA_CACHE", cfg.pronunciada_cache())
    # keep any HuggingFace fallback inside the project, never the user profile
    os.environ.setdefault("HF_HOME", str(cfg.models_dir / "huggingface"))
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def get_scorer(cfg: CoachConfig, lang: str = "en"):
    global _SCORER
    _prepare_env(cfg)
    if _SCORER is None:
        from pronunciada import Scorer
        _SCORER = Scorer(lang, threads=min(6, os.cpu_count() or 4))
    return _SCORER


@lru_cache(maxsize=32)
def _timings_cached(path: str, text: str, lang: str) -> Any:
    from pronunciada import timings
    return timings(path, text, lang=lang)


def align(audio_path: str | Path, text: str, cfg: CoachConfig, lang: str = "en") -> dict:
    """Forced alignment of known text to audio: word and sound timestamps.

    This is alignment, not transcription: the text is required and is never
    guessed. It replaces MFA here because Pronunciada already ships a
    CTC-based aligner that runs on CPU and installs with plain pip.
    """
    _prepare_env(cfg)
    res = _timings_cached(str(Path(audio_path).resolve()), text, lang)
    words = []
    for w in res.words:
        words.append({
            "text": w.text,
            "start": round(float(w.start), 3) if w.start is not None else None,
            "end": round(float(w.end), 3) if w.end is not None else None,
            "found": bool(getattr(w, "found", True)) and w.start is not None,
            "sounds": [
                {"ipa": s.ipa,
                 "start": round(float(s.start), 3) if s.start is not None else None,
                 "end": round(float(s.end), 3) if s.end is not None else None}
                for s in getattr(w, "sounds", [])
            ],
        })
    return {
        "engine": "pronunciada.timings",
        "lang": lang,
        "words": words,
        "word_count": len(words),
    }


def assess(audio_path: str | Path, text: str, cfg: CoachConfig,
           lang: str = "en", phone_weak_threshold: float = 0.5,
           word_weak_threshold: float = 0.6) -> dict:
    """Score a recording against its transcript.

    Returns only what the model actually reports. A low phone probability is
    labelled "weak_phone" (omission or substitution possible) rather than
    claiming which one happened, because the scorer does not emit the
    recognised substitute phone.
    """
    scorer = get_scorer(cfg, lang)
    res = scorer.score(str(Path(audio_path).resolve()), text)

    words, weak_words, phone_issues, stress_issues, omissions = [], [], [], [], []
    for w in res.words:
        phones = [{
            "ipa": p.ipa,
            "prob": round(float(p.prob), 3),
            "start": round(float(p.start), 3) if p.start is not None else None,
            "end": round(float(p.end), 3) if p.end is not None else None,
            "length_expected": getattr(p, "length_expected", None),
            "length_prob": round(float(p.length_prob), 3) if getattr(p, "length_prob", None) is not None else None,
        } for p in w.phones]
        item = {
            "text": w.text,
            "prob": round(float(w.prob), 3),
            "start": round(float(w.start), 3) if w.start is not None else None,
            "end": round(float(w.end), 3) if w.end is not None else None,
            "omitted": bool(w.omitted),
            "stress_prob": round(float(w.stress_prob), 3) if getattr(w, "stress_prob", None) is not None else None,
            "phones": phones,
            "syllables": [{
                "start": round(float(s.start), 3),
                "end": round(float(s.end), 3),
                "stress_expected": getattr(s, "stress_expected", None),
                "stress_prob": (round(float(s.stress_prob), 3)
                                if getattr(s, "stress_prob", None) is not None else None),
            } for s in getattr(w, "syllables", [])],
        }
        words.append(item)
        if item["omitted"]:
            omissions.append({"word": w.text, "start": item["start"], "end": item["end"]})
        elif item["prob"] < word_weak_threshold:
            weak_words.append({"word": w.text, "prob": item["prob"],
                               "start": item["start"], "end": item["end"]})
        for ph in phones:
            if ph["prob"] < phone_weak_threshold:
                phone_issues.append({
                    "word": w.text, "ipa": ph["ipa"], "prob": ph["prob"],
                    "start": ph["start"], "end": ph["end"],
                    "kind": "weak_phone",
                })
        if item["stress_prob"] is not None and item["stress_prob"] < word_weak_threshold:
            stress_issues.append({
                "word": w.text, "stress_prob": item["stress_prob"],
                "start": item["start"], "end": item["end"],
            })

    return {
        "engine": "pronunciada",
        "lang": lang,
        "sentence": {
            "prob": round(float(res.prob), 3),
            "completeness": round(float(res.completeness), 3) if res.completeness is not None else None,
            "fluency": round(float(res.fluency), 3) if res.fluency is not None else None,
            "nativeness": round(float(res.nativeness), 3) if res.nativeness is not None else None,
            "scores": res.scores if isinstance(res.scores, dict) else None,
        },
        "words": words,
        "summary": {
            "word_count": len(words),
            "weak_words": weak_words,
            "omissions": omissions,
            "phone_issues": phone_issues,
            "stress_issues": stress_issues,
        },
        "limits": [
            "prob estimates how likely a human rater is to accept the pronunciation; it is not an intonation score",
            "weak_phone cannot distinguish omission from substitution",
        ],
    }
