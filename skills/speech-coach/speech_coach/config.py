"""Project-local configuration for Speech Coach.

All paths default to the project directory so nothing is ever written to a
global location. The YAML file in ``.speech-coach/config.yaml`` is optional;
every key has a built-in default.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def detect_project_root() -> Path:
    """Find the project root: explicit env var, else nearest ancestor with
    ``.opencode`` or ``.git``, else the current directory."""
    env = os.environ.get("SPEECH_COACH_ROOT")
    if env:
        return Path(env).resolve()
    here = Path.cwd().resolve()
    for candidate in [here, *here.parents]:
        if (candidate / ".opencode").exists() or (candidate / ".git").exists():
            return candidate
    return here


PROJECT_ROOT = detect_project_root()
STATE_DIR = PROJECT_ROOT / ".speech-coach"
CONFIG_PATH = STATE_DIR / "config.yaml"


@dataclass
class CoachConfig:
    project_root: Path = PROJECT_ROOT
    state_dir: Path = STATE_DIR
    models_dir: Path = STATE_DIR / "models"
    recordings_dir: Path = STATE_DIR / "recordings"
    sessions_dir: Path = STATE_DIR / "sessions"
    sample_rate: int = 16000
    channels: int = 1
    countdown_seconds: int = 3
    silence_threshold_dbfs: float = -45.0
    silence_min_seconds: float = 1.2
    leak_correlation_threshold: float = 0.6
    input_device: int | None = None
    output_device: int | None = None
    level_defaults: dict[str, Any] = field(default_factory=lambda: {
        "A2": {"target_wpm": [90, 140], "min_words": 15},
        "B1": {"target_wpm": [110, 160], "min_words": 30},
        "B2": {"target_wpm": [120, 175], "min_words": 40},
        "C1": {"target_wpm": [130, 190], "min_words": 50},
    })

    @classmethod
    def load(cls, path: Path | None = None) -> "CoachConfig":
        cfg = cls()
        p = path or CONFIG_PATH
        if p.exists():
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            for key, value in data.items():
                if not hasattr(cfg, key):
                    continue
                cur = getattr(cfg, key)
                if isinstance(cur, Path):
                    value = Path(value)
                    if not value.is_absolute():
                        value = cfg.project_root / value
                setattr(cfg, key, value)
        return cfg

    def ensure_dirs(self) -> None:
        for d in (self.models_dir, self.recordings_dir, self.sessions_dir):
            d.mkdir(parents=True, exist_ok=True)

    def pronunciada_cache(self) -> str:
        return str(self.models_dir / "pronunciada")
