"""Turn measurements into a structured assessment.

Rules enforced here:
- only dimensions with real measurements get a score;
- emotion, attitude and semantic emphasis are NOT_ASSESSED without a
  validated local model;
- the overall number averages *assessed* components only and reports its
  coverage, so a pronunciation score is never presented as a full speaking
  score.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _score_0_100(value: float | None) -> float | None:
    return None if value is None else round(max(0.0, min(100.0, value)), 1)


def _component(status: str, score: float | None = None, source: str = "",
               detail: Any = None, reason: str | None = None) -> dict:
    out: dict[str, Any] = {"status": status}
    if score is not None:
        out["score_0_100"] = score
    if source:
        out["source"] = source
    if detail is not None:
        out["detail"] = detail
    if reason:
        out["reason"] = reason
    return out


def _stress_score(stress: dict | None) -> float | None:
    if not stress or stress.get("mean_contrast") is None:
        return None
    return _score_0_100(50 + stress["mean_contrast"] * 50)


def _intonation_score(intonation: list[dict]) -> tuple[float | None, int]:
    checked = [c for c in intonation if c.get("matches_reference") is not None]
    if not checked:
        return None, 0
    hits = sum(1 for c in checked if c["matches_reference"])
    return _score_0_100(hits / len(checked) * 100), len(checked)


def _pause_score(global_metrics: dict, ref_pause_total: float, user_pause_total: float) -> float | None:
    delta = abs(user_pause_total - ref_pause_total)
    return _score_0_100(100 - delta * 25)


def _rhythm_score(ref_npvi: float | None, user_npvi: float | None) -> float | None:
    if not ref_npvi or not user_npvi:
        return None
    ratio = user_npvi / ref_npvi
    return _score_0_100(100 - abs(ratio - 1.0) * 100)


def build_issues(pron: dict, comparison: dict) -> list[dict]:
    issues: list[dict] = []
    for w in pron["summary"]["weak_words"]:
        issues.append({
            "type": "word_pronunciation",
            "word": w["word"],
            "start": w["start"], "end": w["end"],
            "measured": f"单词置信度 {w['prob']}",
            "suggestion": "先慢速拆音节，再放回原句；注意词重音位置。",
            "drill": "单词 3 遍 → 目标句 3 遍 → 完整段落 2 遍",
        })
    for o in pron["summary"]["omissions"]:
        issues.append({
            "type": "word_omission",
            "word": o["word"], "start": o["start"], "end": o["end"],
            "measured": "该词未被识别到（遗漏）",
            "suggestion": "确认是否漏读或吞音；跟着原声逐词放慢。",
            "drill": "听原声 → 逐词跟读 → 整句 3 遍",
        })
    for p in pron["summary"]["phone_issues"][:12]:
        issues.append({
            "type": "phoneme_weak",
            "word": p["word"], "phoneme": p["ipa"],
            "start": p["start"], "end": p["end"],
            "measured": f"音素 /{p['ipa']}/ 置信度 {p['prob']}（遗漏或替换均可能）",
            "suggestion": "对照词典音标，放慢发音，确认口型与尾音。",
            "drill": "最小对立词 3 组 → 单词 3 遍 → 原句 3 遍",
        })
    for s in pron["summary"]["stress_issues"][:8]:
        issues.append({
            "type": "word_stress",
            "word": s["word"], "start": s["start"], "end": s["end"],
            "measured": f"词重音置信度 {s['stress_prob']}",
            "suggestion": "突出目标重读音节，压缩其余音节。",
            "drill": "拍手打重音 → 单词 3 遍 → 原句 3 遍",
        })
    for row in comparison["words"]:
        if row["status"] != "matched":
            continue
        ratio = row.get("duration_ratio_vs_reference_tempo")
        if ratio and (ratio > 1.45 or ratio < 0.6):
            issues.append({
                "type": "word_duration",
                "word": row["word"],
                "start": row["user"]["start"], "end": row["user"]["end"],
                "measured": f"相对参考时长比 {ratio}（已扣除整体语速差）",
                "suggestion": "过长则压缩、过短则拉长；跟着原声打节拍。",
                "drill": "同一词跟读 5 遍，保持与参考相同的相对长度",
            })
        c = row.get("contour")
        if c and c.get("assessed") and c["correlation"] is not None and c["correlation"] < 0.2:
            issues.append({
                "type": "word_pitch_contour",
                "word": row["word"],
                "start": row["user"]["start"], "end": row["user"]["end"],
                "measured": f"词内音高走势相关 r={c['correlation']}，RMSE={c['rmse_st']} 半音",
                "suggestion": "注意词内的升降方向，不要平调。",
                "drill": "哼唱旋律 → 带感情朗读 → 跟原声同步 3 遍",
            })
    for c in comparison["intonation"]:
        if c.get("matches_reference") is False:
            issues.append({
                "type": "clause_intonation",
                "clause": c["clause"],
                "start": c["start"], "end": c["end"],
                "measured": f"参考：{c['reference']['direction']}，你：{c['user']['direction']}；期望：{c['expected']}",
                "suggestion": "句末方向要与参考一致：陈述降、一般疑问升、列举非末项略升。",
                "drill": "单独练该从句 3 遍 → 接上前半句 → 整句 3 遍",
            })
    issues.sort(key=lambda x: (x.get("type") != "word_omission", x.get("start") or 0))
    return issues


def assess(pron: dict, comparison: dict, level: str = "B2",
           recording: dict | None = None, material: dict | None = None,
           config_targets: dict | None = None,
           suppress_pronunciation: bool = False,
           suppression_reason: str | None = None) -> dict:
    sentence = pron["sentence"]
    phones = [p["prob"] for w in pron["words"] for p in w["phones"]]
    phoneme_score = _score_0_100(sum(phones) / len(phones) * 100) if phones else None
    pronunciation_score = _score_0_100(sentence["prob"] * 100)

    contour = comparison["global"]["pitch_contour_similarity"]
    contour_score = (_score_0_100((contour["correlation"] + 1) / 2 * 100)
                     if contour.get("assessed") and contour.get("correlation") is not None else None)
    intonation_score, intonation_checked = _intonation_score(comparison["intonation"])
    rate = comparison["global"]["rate"]
    rate_score = rate.get("score")
    rhythm_score = _rhythm_score(comparison["global"].get("rhythm_npvi_reference_word"),
                                 comparison["user"].get("rhythm_npvi_word"))
    pause_score = _pause_score(comparison["global"],
                               comparison["reference"]["pauses"]["total_seconds"],
                               comparison["user"]["pauses"]["total_seconds"])
    stress_score = _stress_score(comparison.get("stress"))

    components = {
        "pronunciation": _component("ASSESSED", pronunciation_score, "Pronunciada sentence prob",
                                    {"sentence_prob": sentence["prob"], "completeness": sentence["completeness"],
                                     "fluency": sentence["fluency"], "nativeness": sentence["nativeness"]}),
        "phoneme_accuracy": _component("ASSESSED" if phoneme_score is not None else "NOT_ASSESSED",
                                       phoneme_score, "Pronunciada per-sound probabilities",
                                       {"sounds_scored": len(phones)}),
        "word_stress": _component("ASSESSED" if stress_score is not None else "NOT_ASSESSED",
                                  stress_score, "Parselmouth prominence (duration+F0+intensity, z-scored)",
                                  comparison.get("stress"),
                                  None if stress_score is not None else "没有可用的音节级对齐"),
        "pitch_contour": _component("ASSESSED" if contour_score is not None else "NOT_ASSESSED",
                                    contour_score, "Parselmouth F0 semitones vs reference contour",
                                    contour,
                                    None if contour_score is not None else contour.get("reason", "轮廓过于平坦或音频过短")),
        "intonation": _component("ASSESSED" if intonation_score is not None else "NOT_ASSESSED",
                                 intonation_score, "final F0 slope per clause vs reference",
                                 {"clauses_checked": intonation_checked}),
        "rhythm": _component("ASSESSED" if rhythm_score is not None else "NOT_ASSESSED",
                             rhythm_score, "word-duration nPVI user vs reference",
                             {"reference_npvi": comparison["global"].get("rhythm_npvi_reference_word"),
                              "user_npvi": comparison["user"].get("rhythm_npvi_word"),
                              "user_syllable_npvi": comparison["user"].get("rhythm_npvi_syllable")}),
        "rate": _component("ASSESSED" if rate_score is not None else "NOT_ASSESSED",
                           _score_0_100(rate_score), "words per minute vs reference",
                           rate),
        "pause": _component("ASSESSED" if pause_score is not None else "NOT_ASSESSED",
                            pause_score, "internal pause time vs reference",
                            {"reference": comparison["reference"]["pauses"],
                             "user": comparison["user"]["pauses"]}),
    }

    natural_parts = [x for x in (contour_score, intonation_score, rhythm_score, rate_score, pause_score)
                     if x is not None]
    naturalness_score = _score_0_100(sum(natural_parts) / len(natural_parts)) if natural_parts else None
    components["naturalness"] = _component(
        "PARTIAL" if naturalness_score is not None else "NOT_ASSESSED",
        naturalness_score,
        "仅基于可测韵律子项（音高走势/句调/节奏/语速/停顿）",
        {"sub_scores": {"pitch_contour": contour_score, "intonation": intonation_score,
                        "rhythm": rhythm_score, "rate": rate_score, "pause": pause_score}},
        "情感、态度和语义层面的表达意图没有可靠的本地模型，未评估",
    )
    components["emotion_attitude"] = _component(
        "NOT_ASSESSED", None, "", None,
        "没有经过验证的本地情感/态度模型；不做规则或文字推测",
    )
    components["information_focus"] = _component(
        "NOT_ASSESSED", None, "", {"measured_stress": comparison.get("stress")},
        "信息重音是否恰当需要理解说话意图；仅提供可测的重音分布",
    )

    no_speech = (sentence.get("completeness") == 0
                 or (bool(pron.get("words")) and all(w["omitted"] for w in pron["words"])))
    if no_speech:
        suppress_pronunciation = True
        suppression_reason = "未识别到有效语音：请确认麦克风可用，并在录音时开口跟读"

    if suppress_pronunciation:
        for key in ("pronunciation", "phoneme_accuracy", "word_stress"):
            comp = components[key]
            old = comp.get("score_0_100")
            components[key] = {
                "status": "NOT_ASSESSED",
                "source": comp.get("source", ""),
                "reason": suppression_reason or "录音条件不可靠，发音分被抑制",
                "detail": {"suppressed_score": old, **({"detail": comp["detail"]} if "detail" in comp else {})},
            }

    scored = {k: v["score_0_100"] for k, v in components.items()
              if v["status"] == "ASSESSED" and v.get("score_0_100") is not None}
    weights = {"pronunciation": 0.35, "phoneme_accuracy": 0.15, "word_stress": 0.10,
               "pitch_contour": 0.10, "intonation": 0.10, "rhythm": 0.05,
               "rate": 0.075, "pause": 0.075}
    wsum = sum(weights[k] for k in scored)
    overall = (round(sum(scored[k] * weights[k] for k in scored) / wsum, 1)
               if wsum and len(scored) >= 3 else None)

    flatness = comparison["user"]["pitch"]
    monotone_flag = (not no_speech and flatness["range_st_p10_p90"] is not None
                     and flatness["range_st_p10_p90"] < 2.0)

    return {
        "level": level,
        "assessed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "material": material or {},
        "recording": recording or {},
        "components": components,
        "overall": {
            "score_0_100": overall,
            "label": "综合（仅含已评估维度，不等同于完整口语评分）",
            "coverage": f"{len(scored)}/{len(weights)}",
            "included": list(scored),
            "excluded_not_assessed": [k for k, v in components.items() if v["status"] == "NOT_ASSESSED"],
        },
        "monotone_indicator": {
            "assessed": (not no_speech) and flatness["range_st_p10_p90"] is not None,
            "f0_range_st_p10_p90": flatness["range_st_p10_p90"],
            "flag": monotone_flag,
            "note": "音域已按说话人自身中位数归一化；该指标只提示平调倾向，不是自然度总分",
        },
        "issues": ([{
            "type": "no_speech",
            "word": None,
            "start": 0.0,
            "end": round(float(recording.get("seconds", 0.0)), 2) if recording else None,
            "measured": suppression_reason or "未识别到有效语音",
            "suggestion": "检查默认麦克风、系统输入音量与静音键；戴耳机后重录。",
            "drill": "先录 5 秒自测：python -m speech_coach record --out test.wav --seconds 5",
        }] if no_speech else build_issues(pron, comparison)),
        "evidence": {
            "pronunciation_sentence": sentence,
            "prosody_reference": comparison["reference"],
            "prosody_user": comparison["user"],
            "prosody_global": comparison["global"],
        },
        "limits": pron.get("limits", []),
    }
