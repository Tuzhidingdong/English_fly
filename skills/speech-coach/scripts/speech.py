#!/usr/bin/env python3
"""Launcher for the Speech Coach engine bundled with this skill.

Usage (from the project root):

    python skills/speech-coach/scripts/speech.py doctor
    python skills/speech-coach/scripts/speech.py session --reference ref.wav --text-file ref.txt --level B2
"""
from pathlib import Path
import sys

SKILL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_DIR))

from speech_coach.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
