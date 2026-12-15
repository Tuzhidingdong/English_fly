"""Reference/user alignment and word matching.

Design decision on MFA: Montreal Forced Aligner needs Kaldi plus a conda-style
toolchain and acoustic dictionaries; on this Windows machine that is a heavy,
fragile install. Pronunciada already ships a CPU CTC aligner that returns word
and sound timestamps for known text, so it is used here instead. See
``pronunciation.align``. This is forced alignment, never transcription.
"""
from __future__ import annotations

import difflib
import re
from pathlib import Path

from . import pronunciation
from .config import CoachConfig

TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:'[A-Za-z]+)?")


def normalize_word(text: str) -> str:
    return text.strip().lower().strip(".,!?;:\"“”")


def align_pair(reference_audio: str | Path, user_audio: str | Path, text: str,
               cfg: CoachConfig) -> dict:
    ref = pronunciation.align(reference_audio, text, cfg)
    user = pronunciation.align(user_audio, text, cfg)
    return {"reference": ref, "user": user}


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def sentence_spans(text: str, aligned_words: list[dict]) -> list[dict]:
    """Map sentences to time spans using the aligned word list."""
    aligned_words = [w for w in aligned_words
                     if w.get("start") is not None and w.get("end") is not None]
    sentences = split_sentences(text)
    counts = [len(TOKEN_RE.findall(s)) for s in sentences]
    total = sum(counts)
    n = len(aligned_words)
    if not sentences or n == 0:
        return []
    if total != n:
        # proportional fallback when the tokenizer and the aligner disagree
        counts = [max(1, round(c * n / max(total, 1))) for c in counts]
        diff = n - sum(counts)
        counts[-1] += diff
    spans, i = [], 0
    for sent, c in zip(sentences, counts):
        chunk = aligned_words[i: i + c]
        i += c
        if not chunk:
            continue
        spans.append({
            "sentence": sent,
            "start": chunk[0]["start"],
            "end": chunk[-1]["end"],
            "word_start_index": i - c,
            "word_end_index": i,
        })
    return spans


def match_words(ref_words: list[dict], user_words: list[dict]) -> list[dict]:
    """Pair words by text sequence, keeping gaps visible."""
    a = [normalize_word(w["text"]) for w in ref_words]
    b = [normalize_word(w["text"]) for w in user_words]
    sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
    pairs = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                pairs.append({"status": "matched", "reference": ref_words[i1 + k],
                              "user": user_words[j1 + k]})
        elif tag == "replace":
            for k in range(max(i2 - i1, j2 - j1)):
                pairs.append({
                    "status": "mismatch",
                    "reference": ref_words[i1 + k] if i1 + k < i2 else None,
                    "user": user_words[j1 + k] if j1 + k < j2 else None,
                })
        elif tag == "delete":
            for k in range(i1, i2):
                pairs.append({"status": "missing_in_user", "reference": ref_words[k], "user": None})
        elif tag == "insert":
            for k in range(j1, j2):
                pairs.append({"status": "extra_in_user", "reference": None, "user": user_words[k]})
    return pairs
