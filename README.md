# English_fly

A project-local collection of English-learning agent skills focused on listening, speaking, pronunciation, and shadowing practice.

This repository packages six skills from [nexaforgelab/english-skill](https://github.com/nexaforgelab/english-skill) with their original skill instructions, profiles, agent metadata, and validation/session scripts. It also includes the shared runtime required by those scripts, plus `speech-coach`, a local headless speech-assessment skill built in this repository.

## Included skills

| Skill | Purpose |
|---|---|
| `shadowing-agent` | Guided, structured shadowing practice |
| `shadowing-practice` | Short-form daily shadowing drills |
| `blind-listening` | Listening without transcript/subtitles first |
| `listening-training` | Intensive + extensive listening practice |
| `speaking-partner` | Open-ended conversational speaking practice |
| `pronunciation-correction` | Targeted pronunciation diagnosis and drills |
| `speech-coach` | Local headless pronunciation, stress, intonation and rhythm assessment from real recordings |

## Layout

- `skills/<skill-name>/SKILL.md`: agent instructions
- `skills/<skill-name>/agents/openai.yaml`: display metadata
- `skills/<skill-name>/references/skill_profile.json`: structured skill profile
- `skills/<skill-name>/scripts/`: session generator and package validator
- `skills/speech-coach/speech_coach/`: the Speech Coach engine (Pronunciada + Parselmouth)
- `english_skill_runtime.py`: shared runtime used by the skill scripts
- `english_agent_core.py`: optional SQLite-backed learning-event/review helpers
- `scripts/`: collection-level validation and smoke tests

## Use with OpenCode (project-local, not global)

Copy the skill folders from `skills/` into the target project's:

```text
<target-project>/.opencode/skills/<skill-name>/
```

Also copy `english_skill_runtime.py` and `english_agent_core.py` to the target project root if you want to run the bundled Python session/validation scripts. The skills themselves can still be discovered from their `SKILL.md` files.

`speech-coach` additionally needs a project-local virtual environment for its engine:

```powershell
python -m venv <target-project>/.venv-speech
<target-project>/.venv-speech/Scripts/python.exe -m pip install -r skills/speech-coach/requirements.txt
```

Its models, recordings and sessions stay in `<target-project>/.speech-coach/` (git-ignored).

Do not install under a user-wide/global skills directory.

## Validate

Python 3.10+; no third-party Python packages are required for the collection audit and smoke tests.

```bash
python scripts/audit_skill_resources.py --root skills --format text
python scripts/test_enhanced_skills.py --root skills
```

## License and attribution

The imported skill resources are redistributed under Apache License 2.0. See [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
