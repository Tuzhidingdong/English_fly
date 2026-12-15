"""Command line interface for Speech Coach.

Examples::

    python -m speech_coach doctor
    python -m speech_coach devices
    python -m speech_coach play --reference reference.wav
    python -m speech_coach record --out take.wav --seconds 20
    python -m speech_coach assess --audio take.wav --text-file reference.txt --reference reference.wav --level B2
    python -m speech_coach session --reference reference.wav --text-file reference.txt --mode shadowing --level B2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import audio_io, report
from .session import SpeechCoach


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def _text(args) -> str:
    if getattr(args, "text_file", None):
        return Path(args.text_file).read_text(encoding="utf-8").strip()
    return (getattr(args, "text", None) or "").strip()


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="speech_coach", description="Local headless English speech coach")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="检查依赖、模型、设备和目录")

    sub.add_parser("devices", help="列出默认麦克风/扬声器")

    play = sub.add_parser("play", help="播放参考音频")
    play.add_argument("--reference", required=True)

    rec = sub.add_parser("record", help="录制用户音频")
    rec.add_argument("--out", required=True)
    rec.add_argument("--seconds", type=float, default=20.0)
    rec.add_argument("--countdown", type=int, default=None)
    rec.add_argument("--input-device", type=int, default=None)
    rec.add_argument("--no-silence-stop", action="store_true")

    al = sub.add_parser("align", help="对已知原文做强制对齐")
    al.add_argument("--audio", required=True)
    al.add_argument("--text-file")
    al.add_argument("--text")
    al.add_argument("--json", action="store_true")

    ass = sub.add_parser("assess", help="评估一段已有录音")
    ass.add_argument("--audio", required=True)
    ass.add_argument("--reference")
    ass.add_argument("--text-file")
    ass.add_argument("--text")
    ass.add_argument("--level", default="B2")
    ass.add_argument("--out-json")
    ass.add_argument("--out-report")
    ass.add_argument("--json", action="store_true")

    pro = sub.add_parser("prosody", help="只做韵律分析（无需原文，适合自由口语）")
    pro.add_argument("--audio", required=True)
    pro.add_argument("--json", action="store_true")

    ses = sub.add_parser("session", help="完整训练：录音 + 分析 + 报告")
    ses.add_argument("--reference", required=True)
    ses.add_argument("--text-file")
    ses.add_argument("--text")
    ses.add_argument("--mode", choices=["shadowing", "imitation"], default="shadowing")
    ses.add_argument("--level", default="B2")
    ses.add_argument("--seconds", type=float, default=None)
    ses.add_argument("--countdown", type=int, default=None)
    ses.add_argument("--input-device", type=int, default=None)
    ses.add_argument("--output-device", type=int, default=None)
    ses.add_argument("--no-save", action="store_true")
    ses.add_argument("--out-report")
    ses.add_argument("--json", action="store_true")

    stu = sub.add_parser("studio", help="启动本地网页录音操作台")
    stu.add_argument("--reference", required=True)
    stu.add_argument("--text-file", required=True)
    stu.add_argument("--mode", choices=["shadowing", "imitation", "free"], default="shadowing")
    stu.add_argument("--level", default="B2")
    stu.add_argument("--port", type=int, default=8765)

    hist = sub.add_parser("history", help="查看历史测评")
    hist.add_argument("--material-hash")
    hist.add_argument("--limit", type=int, default=10)
    hist.add_argument("--json", action="store_true")

    cmp_ = sub.add_parser("compare", help="比较两次同材料测评")
    cmp_.add_argument("--a", required=True)
    cmp_.add_argument("--b", required=True)

    return p


def main(argv: list[str] | None = None) -> int:
    _utf8()
    args = build_parser().parse_args(argv)
    coach = SpeechCoach()
    if getattr(args, "input_device", None) is not None:
        coach.cfg.input_device = args.input_device
    if getattr(args, "output_device", None) is not None:
        coach.cfg.output_device = args.output_device

    if args.command == "studio":
        from .studio import main as studio_main
        return studio_main(["--reference", args.reference, "--text-file", args.text_file,
                            "--mode", args.mode, "--level", args.level,
                            "--port", str(args.port)])

    if args.command == "doctor":
        d = coach.doctor()
        print(f"Speech Coach doctor  ({d['platform']})")
        for c in d["checks"]:
            print(f"[{'OK' if c['ok'] else '!!'}] {c['name']}: {c['value']}")
        print(f"input device: {d['devices']['input']} / output device: {d['devices']['output']}")
        for k, v in d["paths"].items():
            print(f"{k}: {v}")
        return 0 if d["ok"] else 2

    if args.command == "devices":
        d = coach.list_devices()
        print(f"默认输入: {d['input']}  默认输出: {d['output']}")
        for dev in d["devices"]:
            print(f"[{dev['index']:>2}] in={dev['max_input_channels']} out={dev['max_output_channels']} "
                  f"{dev['hostapi']} | {dev['name']}")
        return 0

    if args.command == "play":
        print(coach.play_reference(args.reference))
        return 0

    if args.command == "record":
        rec = coach.record(args.out, seconds=args.seconds, countdown=args.countdown,
                           silence_stop=not args.no_silence_stop,
                           on_status=lambda m: print(m, flush=True))
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0

    if args.command == "align":
        out = coach.align(args.audio, _text(args))
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.json
              else f"对齐 {out['word_count']} 个词，引擎 {out['engine']}")
        return 0

    if args.command == "assess":
        text = _text(args)
        pron = coach.assess_pronunciation(args.audio, text)
        pros = coach.assess_prosody(args.audio)
        result = {"pronunciation": pron, "prosody": pros}
        if args.reference:
            comparison = coach.compare_reference(args.reference, args.audio, text, pron["words"])
            from . import assessment, audio_io
            user_audio, user_sr = audio_io.load_audio(args.audio)
            ref_audio, _ = audio_io.load_audio(args.reference, target_sr=user_sr)
            echo = audio_io.reference_leak_score(ref_audio, user_audio, user_sr)
            rec_seconds = round(len(user_audio) / user_sr, 2)
            result = assessment.assess(
                pron, comparison, level=args.level,
                recording={"path": args.audio, "seconds": rec_seconds,
                           "sample_rate": user_sr,
                           "rms_dbfs": round(audio_io._dbfs(user_audio), 2)},
                material={"reference_audio": args.reference,
                          "mode": "assessment-only", "echo_check": echo},
                suppress_pronunciation=echo.get("leak_suspected", False),
                suppression_reason=("参考音频疑似泄漏进录音，发音分不可信；请戴耳机重录"
                                    if echo.get("leak_suspected") else None))
        if args.out_json:
            Path(args.out_json).write_text(report.to_json(result), encoding="utf-8")
        if args.json:
            print(report.to_json(result))
        else:
            md = report.to_markdown(result) if "components" in result else (
                f"发音置信度: {pron['sentence']['prob']}\n韵律: {json.dumps(pros, ensure_ascii=False)}")
            if args.out_report:
                Path(args.out_report).write_text(md, encoding="utf-8")
            print(md)
        return 0

    if args.command == "prosody":
        out = coach.assess_prosody(args.audio)
        print(json.dumps(out, ensure_ascii=False, indent=2) if args.json
              else f"时长 {out['duration']}s | 音高范围 {out['pitch']['range_st_p10_p90']} 半音 | "
                   f"停顿 {out['pauses']['count']} 处/{out['pauses']['total_seconds']}s")
        return 0

    if args.command == "session":
        result = coach.record_and_assess(
            args.reference, _text(args), mode=args.mode, level=args.level,
            seconds=args.seconds, countdown=args.countdown,
            on_status=lambda m: print(m, flush=True), save=not args.no_save,
        )
        if args.json:
            print(report.to_json(result))
        else:
            md = result.get("report_markdown") or report.to_markdown(result)
            if args.out_report:
                Path(args.out_report).write_text(md, encoding="utf-8")
            print(md)
        return 0 if result.get("ok") else 1

    if args.command == "history":
        rows = coach.history(args.material_hash, args.limit)
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            if not rows:
                print("暂无历史记录。")
            for r in rows:
                print(f"{r['created_at']}  {r['level']}  {r['mode']}  "
                      f"综合={r.get('overall')}  发音={r.get('pronunciation')}  {r['material_name']}")
        return 0

    if args.command == "compare":
        print(json.dumps(coach.compare_sessions(args.a, args.b), ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
