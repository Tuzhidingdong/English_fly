"""Human-readable Chinese report and JSON helpers."""
from __future__ import annotations

import json

STATUS_ZH = {"ASSESSED": "已评估", "PARTIAL": "部分评估", "NOT_ASSESSED": "未评估"}


def to_json(result: dict, indent: int = 2) -> str:
    return json.dumps(result, ensure_ascii=False, indent=indent)


def _fmt(value, unit: str = "") -> str:
    if value is None:
        return "—"
    return f"{value}{unit}"


def _component_line(name: str, comp: dict) -> str:
    status = STATUS_ZH.get(comp["status"], comp["status"])
    score = comp.get("score_0_100")
    if score is None:
        return f"- {name}：{status}（{comp.get('reason', '无可靠测量')}）"
    return f"- {name}：{score}/100（{status}）"


def to_markdown(result: dict, tracking: dict | None = None) -> str:
    m = result.get("material", {})
    r = result.get("recording", {})
    c = result["components"]
    lines: list[str] = []
    lines.append("## 本次训练")
    lines.append(f"- 训练材料：{m.get('name', '未命名')}")
    lines.append(f"- 难度：{result.get('level', '—')}")
    lines.append(f"- 录音时长：{_fmt(r.get('seconds'), ' 秒')}（有效语音 {_fmt(r.get('speech_seconds'), ' 秒')}）")
    lines.append(f"- 参考音频：{m.get('reference_audio', '未提供')}")
    lines.append(f"- 模式：{m.get('mode', '—')}")
    if m.get("echo_check"):
        e = m["echo_check"]
        state = "疑似参考音频泄漏" if e.get("leak_suspected") else "未发现明显泄漏"
        lines.append(f"- 回声/泄漏检查：{state}（相关 {e.get('correlation')}，延迟 {e.get('lag_seconds')}s）")
    lines.append("")

    lines.append("## 发音准确度")
    lines.append(_component_line("整句发音", c["pronunciation"]))
    lines.append(_component_line("音素准确度", c["phoneme_accuracy"]))
    lines.append(_component_line("单词重音", c["word_stress"]))
    ev = result.get("evidence", {}).get("pronunciation_sentence", {})
    if ev:
        lines.append(f"- 置信度 {ev.get('prob')} / 完整度 {_fmt(ev.get('completeness'))} / "
                     f"流利度 {_fmt(ev.get('fluency'))} / 母语相似度 {_fmt(ev.get('nativeness'))}")
    lines.append("")

    lines.append("## 语调与节奏")
    lines.append(_component_line("音高走势", c["pitch_contour"]))
    lines.append(_component_line("句调", c["intonation"]))
    lines.append(_component_line("节奏", c["rhythm"]))
    lines.append(_component_line("语速", c["rate"]))
    lines.append(_component_line("停顿", c["pause"]))
    lines.append(_component_line("表达自然度（可测子项）", c["naturalness"]))
    lines.append(_component_line("情感/态度", c["emotion_attitude"]))
    lines.append(_component_line("信息重音恰当性", c["information_focus"]))
    mono = result.get("monotone_indicator", {})
    if mono.get("assessed"):
        lines.append(f"- 平调提示：F0 范围 {mono['f0_range_st_p10_p90']} 半音"
                     f"{'（偏平）' if mono['flag'] else '（有起伏）'}")
    g = result.get("evidence", {}).get("prosody_global", {})
    if g:
        rate = g.get("rate", {})
        lines.append(f"- 语速：参考 {_fmt(rate.get('reference_wpm'))} wpm，你 {_fmt(rate.get('user_wpm'))} wpm")
        lines.append(f"- 相对语速比：{_fmt(g.get('tempo_ratio_user_over_reference'))}")
        pc = g.get("pitch_contour_similarity", {})
        lines.append(f"- 音高走势相关：{_fmt(pc.get('correlation'))}（RMSE {_fmt(pc.get('rmse_st'))} 半音）")
    lines.append("")

    lines.append("## 综合")
    o = result["overall"]
    lines.append(f"- {o['label']}：{_fmt(o.get('score_0_100'))}/100（覆盖 {o['coverage']} 个维度）")
    if o.get("excluded_not_assessed"):
        lines.append(f"- 未评估：{', '.join(o['excluded_not_assessed'])}")
    lines.append("")

    lines.append("## 重点纠错")
    issues = result.get("issues", [])
    if not issues:
        lines.append("- 未发现达到阈值的具体问题。")
    for it in issues[:8]:
        target = it.get("word") or it.get("clause") or ""
        lines.append(f"### 问题：{target}")
        lines.append(f"- 问题类型：{it['type']}")
        if it.get("phoneme"):
            lines.append(f"- 音素：/{it['phoneme']}/")
        lines.append(f"- 时间位置：{_fmt(it.get('start'))}–{_fmt(it.get('end'))} 秒")
        lines.append(f"- 实际问题：{it['measured']}")
        lines.append(f"- 改进建议：{it['suggestion']}")
        lines.append(f"- 复练：{it['drill']}")
        lines.append("")

    if tracking:
        lines.append("## 改进追踪")
        for line in tracking.get("lines", []):
            lines.append(f"- {line}")
        if tracking.get("not_comparable"):
            lines.append(f"- 不可比较：{tracking['not_comparable']}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
