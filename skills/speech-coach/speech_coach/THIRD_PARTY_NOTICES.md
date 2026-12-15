# Third-party notices

Speech Coach is project-local glue code. It depends on the following packages,
installed only into `E:\IBKR\.venv-speech`.

| Component | License | Use |
| --- | --- | --- |
| [Pronunciada](https://github.com/moglearn/pronunciada) 1.4.0 | Apache-2.0 (code); acoustic model CC BY 4.0; some dictionaries CC BY-SA 4.0 / BSD-2-Clause / MIT | Pronunciation and word-stress scoring, forced alignment |
| [ZIPA](https://github.com/lingjzhu/zipa) (model backbone) | CC BY 4.0 | Acoustic backbone used by Pronunciada |
| [Parselmouth / Praat](https://github.com/YannickJadoul/Parselmouth) 0.4.7 | GPL-3.0 | F0, intensity, pause and duration analysis |
| [sounddevice](https://python-sounddevice.readthedocs.io/) 0.5.6 | MIT | Playback and microphone capture (PortAudio) |
| [soundfile](https://python-soundfile.readthedocs.io/) 0.14.0 | BSD-3-Clause | WAV I/O (libsndfile) |
| [NumPy](https://numpy.org/) 2.5.5 | BSD-3-Clause | Arrays |
| [SciPy](https://scipy.org/) 1.18.1 | BSD-3-Clause | Resampling |
| [onnxruntime](https://onnxruntime.ai/) 1.32.0 | MIT | CPU inference |
| [PyYAML](https://pyyaml.org/) 6.0.5 | MIT | Config |

The pronunciation model is downloaded once from Hugging Face
(`kimitonatsu/pronunciada`) and cached in `.speech-coach/models/pronunciada`.

No audio is uploaded anywhere. Recordings stay in `.speech-coach/recordings/`.
