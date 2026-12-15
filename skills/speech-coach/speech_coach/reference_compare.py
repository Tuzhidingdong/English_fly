"""Compare a user's recording against the reference recording.

Every comparison is relative: pitch is compared in semitones above each
speaker's own median, word durations after removing the global tempo
difference, and stress through within-speaker prominence. Absolute loudness
or a lower voice never counts as an error by itself.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from . import alignment, prosody
from .alignment import TOKEN_RE, normalize_word
from .config import CoachConfig

FUNCTION_WORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "of", "to", "in", "on", "at", "for", "from", "with", "by", "as", "that",
    "this", "these", "those", "it", "its", "and", "or", "but", "so", "not",
    "we", "you", "he", "she", "they", "i", "me", "us", "them", "our", "your",
    "have", "has", "had", "do", "does", "did", "can", "could", "would",
    "should", "will", "just", "than", "then", "there", "here",
}
WH_WORDS = {"what", "why", "how", "when", "where", "who", "which", "whose", "whom"}


def _clause_spans(sentence: dict, aligned_words: list[dict]) -> list[dict]:
    a, b = sentence["word_start_index"], sentence["word_end_index"]
    words = aligned_words[a:b]
    text = sentence["sentence"]
    chunks = [c.strip() for c in re.split(r"[,;:]\s*", text) if c.strip()]
    counts = [len(TOKEN_RE.findall(c)) for c in chunks]
    if sum(counts) != len(words):
        counts = [max(1, round(c * len(words) / max(sum(counts), 1))) for c in counts]
        counts[-1] += len(words) - sum(counts)
    out, i = [], 0
    for idx, (chunk, c) in enumerate(zip(chunks, counts)):
        part = words[i: i + c]
        i += c
        if not part:
            continue
        out.append({
            "text": chunk,
            "start": part[0]["start"],
            "end": part[-1]["end"],
            "is_last_in_sentence": idx == len(chunks) - 1,
            "is_list_item": len(chunks) > 1,
            "sentence_ends_with_question": text.rstrip().endswith("?"),
            "sentence_starts_with_wh": bool(
                text.strip() and normalize_word(text.strip().split()[0]) in WH_WORDS),
        })
    return out


def _expected_direction(clause: dict) -> str:
    if clause["is_last_in_sentence"]:
        if clause["sentence_ends_with_question"] and not clause["sentence_starts_with_wh"]:
            return "rising"
        return "falling"
    if clause["is_list_item"]:
        return "rise_or_level"
    return "fall_or_level"


def _rate_score(ref_wpm: float | None, user_wpm: float | None) -> float | None:
    if not ref_wpm or not user_wpm:
        return None
    ratio = user_wpm / ref_wpm
    if 0.9 <= ratio <= 1.1:
        return 100.0
    return float(max(0.0, 100.0 - abs(ratio - 1.0) * 150))


def _compare_words(ref_words: list[dict], user_words: list[dict],
                   ref_features: list[dict], user_features: list[dict],
                   global_ratio: float,
                   ref_pros: prosody.Prosody, user_pros: prosody.Prosody) -> list[dict]:
    pairs = alignment.match_words(ref_words, user_words)
    # index features by word object identity order
    ref_index = {id(w): i for i, w in enumerate(ref_words)}
    user_index = {id(w): i for i, w in enumerate(user_words)}

    out = []
    for p in pairs:
        if p["status"] != "matched":
            out.append({"status": p["status"],
                        "reference_text": (p["reference"] or {}).get("text"),
                        "user_text": (p["user"] or {}).get("text")})
            continue
        rw, uw = p["reference"], p["user"]
        rf = ref_features[ref_index[id(rw)]]
        uf = user_features[user_index[id(uw)]]
        expected = rf["duration"] * global_ratio if rf["duration"] else None
        dur_ratio = (uf["duration"] / expected) if expected else None
        contour = prosody.contour_similarity(
            prosody.contour_array(ref_pros, rw["start"], rw["end"], 12),
            prosody.contour_array(user_pros, uw["start"], uw["end"], 12),
        )
        out.append({
            "status": "matched",
            "word": rw["text"],
            "reference": rf,
            "user": uf,
            "duration_ratio_vs_reference_tempo": round(dur_ratio, 2) if dur_ratio else None,
            "contour": contour,
        })
    return out


def compare(reference_audio: str | Path, user_audio: str | Path, text: str,
            cfg: CoachConfig, pronunciation_words: list[dict] | None = None) -> dict:
    ref_pros = prosody.analyze(reference_audio)
    user_pros = prosody.analyze(user_audio)
    aligns = alignment.align_pair(reference_audio, user_audio, text, cfg)
    ref_align = [w for w in aligns["reference"]["words"]
                 if w.get("start") is not None and w.get("end") is not None]
    user_align = [w for w in aligns["user"]["words"]
                  if w.get("start") is not None and w.get("end") is not None]

    ref_feat = prosody.word_features(ref_pros, ref_align)
    user_feat = prosody.word_features(user_pros, user_align)

    ref_speech = sum(s["duration"] for s in ref_pros.speech_segments) or ref_pros.duration
    user_speech = sum(s["duration"] for s in user_pros.speech_segments) or user_pros.duration
    global_ratio = (user_speech / ref_speech) if ref_speech else 1.0

    word_table = _compare_words(ref_align, user_align, ref_feat, user_feat,
                                global_ratio, ref_pros, user_pros)

    # pitch contour over matched words, concatenated
    ref_c, user_c = [], []
    for row in word_table:
        if row["status"] != "matched":
            continue
        rw, uw = row["reference"], row["user"]
        ref_c.append(prosody.contour_array(ref_pros, rw["start"], rw["end"], 12))
        user_c.append(prosody.contour_array(user_pros, uw["start"], uw["end"], 12))
    contour_all = prosody.contour_similarity(
        np.concatenate(ref_c) if ref_c else np.array([]),
        np.concatenate(user_c) if user_c else np.array([]),
    )

    # sentence / clause intonation
    sentences = alignment.sentence_spans(text, ref_align)
    user_sentences = alignment.sentence_spans(text, user_align)
    intonation = []
    for idx, s in enumerate(sentences):
        if idx >= len(user_sentences):
            break
        us = user_sentences[idx]
        ref_clauses = _clause_spans(s, ref_align)
        user_clauses = _clause_spans(us, user_align)
        for rc, uc in zip(ref_clauses, user_clauses):
            r_slope = prosody.final_slope(ref_pros, rc["start"], rc["end"])
            u_slope = prosody.final_slope(user_pros, uc["start"], uc["end"])
            expected = _expected_direction(rc)
            intonation.append({
                "clause": rc["text"][:120],
                "start": uc["start"],
                "end": uc["end"],
                "reference": r_slope,
                "user": u_slope,
                "expected": expected,
                "matches_reference": (r_slope["direction"] == u_slope["direction"])
                if r_slope["assessed"] and u_slope["assessed"] else None,
                "matches_expectation": _direction_matches(u_slope["direction"], expected)
                if u_slope["assessed"] else None,
            })

    # stress contrast from syllables (user) and reference
    user_syl = prosody.syllable_features(user_pros, pronunciation_words or [])
    user_stress = prosody.stress_contrast(user_syl)

    # weak forms: function words shorter than content words
    def weak_ratio(feats: list[dict]) -> float | None:
        func = [f["duration"] for f in feats if normalize_word(f["text"]) in FUNCTION_WORDS]
        cont = [f["duration"] for f in feats if normalize_word(f["text"]) not in FUNCTION_WORDS]
        return round(float(np.mean(func) / np.mean(cont)), 2) if func and cont else None

    ref_weak, user_weak = weak_ratio(ref_feat), weak_ratio(user_feat)

    # rhythm: word-level nPVI is comparable between the two recordings;
    # syllable-level nPVI is reported for the user when alignment provides it
    ref_word_npvi = prosody.rhythm_npvi([f["duration"] for f in ref_feat])
    user_word_npvi = prosody.rhythm_npvi([f["duration"] for f in user_feat])
    user_syll_durations = [s["duration"] for s in user_syl]
    user_npvi = prosody.rhythm_npvi(user_syll_durations)

    # pauses
    def pause_summary(p: prosody.Prosody) -> dict:
        internal = [x for x in p.pauses if x["position"] == "internal"]
        return {
            "count": len(internal),
            "total_seconds": round(sum(x["duration"] for x in internal), 2),
            "longest": round(max([x["duration"] for x in internal], default=0.0), 2),
            "positions": [x["start"] for x in internal],
        }

    return {
        "reference": {
            "duration": round(ref_pros.duration, 2),
            "pitch": ref_pros.pitch_stats(),
            "intensity": ref_pros.intensity_stats(),
            "pauses": pause_summary(ref_pros),
            "weak_word_ratio": ref_weak,
        },
        "user": {
            "duration": round(user_pros.duration, 2),
            "pitch": user_pros.pitch_stats(),
            "intensity": user_pros.intensity_stats(),
            "pauses": pause_summary(user_pros),
            "weak_word_ratio": user_weak,
            "rhythm_npvi_syllable": user_npvi,
            "rhythm_npvi_word": user_word_npvi,
        },
        "global": {
            "tempo_ratio_user_over_reference": round(global_ratio, 3),
            "pitch_contour_similarity": contour_all,
            "weak_word_ratio_delta": round((user_weak or 0) - (ref_weak or 0), 2)
            if user_weak is not None and ref_weak is not None else None,
            "pause_delta_seconds": round(
                sum(x["duration"] for x in user_pros.pauses if x["position"] == "internal")
                - sum(x["duration"] for x in ref_pros.pauses if x["position"] == "internal"), 2),
            "rhythm_npvi_reference_word": ref_word_npvi,
            "rate": {
                "reference_wpm": round(len(ref_align) / ref_pros.duration * 60, 1) if ref_pros.duration else None,
                "user_wpm": round(len(user_align) / user_pros.duration * 60, 1) if user_pros.duration else None,
                "score": _rate_score(
                    len(ref_align) / ref_pros.duration * 60 if ref_pros.duration else None,
                    len(user_align) / user_pros.duration * 60 if user_pros.duration else None),
            },
        },
        "words": word_table,
        "intonation": intonation,
        "stress": user_stress,
    }


def _direction_matches(direction: str | None, expected: str) -> bool | None:
    if direction is None:
        return None
    if expected == "falling":
        return direction == "falling"
    if expected == "rising":
        return direction == "rising"
    if expected == "rise_or_level":
        return direction in ("rising", "flat")
    if expected == "fall_or_level":
        return direction in ("falling", "flat")
    return None
