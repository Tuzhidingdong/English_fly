# Third-party notices

## English learning skills

The following skill resources were copied from:

- Upstream: https://github.com/nexaforgelab/english-skill
- Upstream revision: `2ac77d16b3449dd8f6ec814b93063b4f0926c6d8`
- Upstream license: Apache License 2.0
- Included skill folders: `shadowing-agent`, `shadowing-practice`, `blind-listening`, `listening-training`, `speaking-partner`, `pronunciation-correction`

The upstream `LICENSE` is included verbatim at the repository root. Original skill instructions, profiles, metadata, and scaffolding scripts are retained. Repository-level packaging and documentation were added for this collection.

Copyright and license notices in the upstream project remain applicable. The imported materials are provided "AS IS", without warranties or conditions of any kind, as described in Apache License 2.0.

## Speech Coach engine

`skills/speech-coach/speech_coach/` was written for this repository and is distributed under the same Apache License 2.0. It depends at runtime on:

| Component | License | Use |
| --- | --- | --- |
| [Pronunciada](https://github.com/moglearn/pronunciada) | Apache-2.0 (code); acoustic model CC BY 4.0; some dictionaries CC BY-SA 4.0 / BSD-2-Clause / MIT | Pronunciation, word stress, forced alignment |
| [ZIPA](https://github.com/lingjzhu/zipa) (model backbone) | CC BY 4.0 | Acoustic backbone used by Pronunciada |
| [Parselmouth / Praat](https://github.com/YannickJadoul/Parselmouth) | GPL-3.0 | F0, intensity, pause and duration analysis |
| [sounddevice](https://python-sounddevice.readthedocs.io/) | MIT | Playback and microphone capture |
| [soundfile](https://python-soundfile.readthedocs.io/) | BSD-3-Clause | WAV I/O |
| [NumPy](https://numpy.org/) / [SciPy](https://scipy.org/) | BSD-3-Clause | Arrays and resampling |
| [onnxruntime](https://onnxruntime.ai/) | MIT | CPU inference |
| [PyYAML](https://pyyaml.org/) | MIT | Configuration |

These packages are installed into a project-local virtual environment and are not vendored in this repository. The pronunciation model is downloaded once from Hugging Face and cached locally.
