# Speech Coach engine

Local, headless English speech assessment. No GUI, no cloud upload.
This package is bundled with the `speech-coach` skill.

## Install (project only)

```powershell
python -m venv .venv-speech
.venv-speech\Scripts\python.exe -m pip install -r skills\speech-coach\requirements.txt
```

Models, recordings and sessions stay under `<project>/.speech-coach/`.
Nothing is installed globally.

## CLI

```powershell
python skills\speech-coach\scripts\speech.py doctor
python skills\speech-coach\scripts\speech.py devices
python skills\speech-coach\scripts\speech.py play --reference reference.wav
python skills\speech-coach\scripts\speech.py record --out take.wav --seconds 20
python skills\speech-coach\scripts\speech.py prosody --audio take.wav
python skills\speech-coach\scripts\speech.py assess --audio take.wav --reference reference.wav --text-file reference.txt --level B2
python skills\speech-coach\scripts\speech.py session --reference reference.wav --text-file reference.txt --mode shadowing --level B2
python skills\speech-coach\scripts\speech.py studio --reference reference.wav --text-file reference.txt --level B2
python skills\speech-coach\scripts\speech.py history
python skills\speech-coach\scripts\speech.py compare --a <session-id> --b <session-id>
```

## Python API

```python
from speech_coach import SpeechCoach

coach = SpeechCoach()
result = coach.record_and_assess(
    reference_audio="reference.wav",
    reference_text="English source text",
    mode="shadowing",   # or "imitation"
    level="B2",
)
print(result["report_markdown"])
```

Also available: `doctor()`, `list_devices()`, `play_reference()`, `record()`,
`align()`, `assess_pronunciation()`, `assess_prosody()`,
`compare_reference()`, `generate_report()`, `history()`, `compare_sessions()`.

## What is measured, and by what

| Dimension | Engine | Notes |
| --- | --- | --- |
| Sentence / word / phoneme accuracy | Pronunciada (ONNX, CPU) | Needs the transcript; also reports word-stress confidence |
| Word and sound timestamps | Pronunciada forced alignment | Alignment, not transcription |
| F0, intensity, pauses, rate, rhythm | Parselmouth (Praat library) | F0 compared in semitones relative to each speaker's median |
| Syllable prominence / stress contrast | Parselmouth + aligned syllables | Duration + F0 excursion + intensity, z-scored within the take |
| Intonation per clause | Parselmouth final F0 slope | Compared with the reference and with punctuation-based expectation |
| Emotion / attitude | none | Always `NOT_ASSESSED` |
| Semantic information focus | none | Always `NOT_ASSESSED` |

The overall score averages assessed components only and reports its coverage.
It is explicitly not a complete speaking score.

## Design notes

- **MFA was evaluated and not used.** It requires Kaldi plus a conda-style
  toolchain on Windows. Pronunciada's CTC aligner provides word and sound
  timestamps on CPU with a plain pip install. See `alignment.py`.
- **Echo/leak check.** In shadowing mode the recorded energy envelope is
  cross-correlated with the reference; a high correlation suppresses the
  pronunciation score and asks for headphones.
- **Comparability.** History only compares sessions with the same material
  hash, mode, level and sample rate.
- **No background listening.** The microphone opens only inside an explicit
  `record` / `session` / `studio` submission.

## Limits

- Pronunciada returns a confidence for the expected phone; it does not name a
  substituted phone, so issues are labelled `weak_phone` (omission or
  substitution possible).
- Prosody scoring is comparative and cue-based. It does not claim to judge
  emotion, politeness or communicative intent.
- Reference material should be a human recording. Synthesised TTS audio is a
  pipeline stand-in only and should be labelled as such.

## Third-party notices

See `THIRD_PARTY_NOTICES.md`.
