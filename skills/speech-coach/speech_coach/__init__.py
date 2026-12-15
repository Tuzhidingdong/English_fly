"""Speech Coach: local, headless English speech assessment for the
English learning skills in this project.

Public entry point::

    from speech_coach import SpeechCoach

    coach = SpeechCoach()
    result = coach.record_and_assess(
        reference_audio="reference.wav",
        reference_text="English source text",
        mode="shadowing",
        level="B2",
    )
"""
from .config import CoachConfig
from .session import SpeechCoach

__all__ = ["SpeechCoach", "CoachConfig"]
__version__ = "0.1.0"
