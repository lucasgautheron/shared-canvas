# Agent instructions

This repository is a standalone PsyNet experiment. Prefer PsyNet's built-in
experiment APIs and demos over bespoke framework code, and keep changes focused
on the experiment requested by the user.

## PsyNet v14 source of truth

Before implementing or reviewing the experiment, read and follow:

- `~/PsyNet/AGENTS.md`
- `~/PsyNet/psynet/resources/experiment_scripts/AGENTS.md`
- relevant canonical skills under `~/PsyNet/.cursor/skills/experiment/`

Core experiment skills include:

- `explore-psynet-repository/SKILL.md`
- `implement-experiment/SKILL.md`
- `develop-experiment-back-end/SKILL.md`
- `develop-experiment-front-end/SKILL.md`

Use the other local experiment skills when relevant, including synchronous and
realtime experiments, Playwright testing, simulation, translation, participant
filtering, quality telemetry, deployment, monitoring, and participant video.

Do not use the external `pmcharrison/PsyNetSkills` repository as guidance.
Treat local generated skill copies as PsyNet-managed; edit canonical skills in
`~/PsyNet` rather than generated experiment copies.

## Standard validation

Follow the local PsyNet v14 experiment instructions. In particular:

- Do not run `python experiment.py` to validate imports.
- Activate the experiment `.venv`, then run `psynet test local`.
- Run PsyNet commands with sandboxing disabled.
- Ask before creating a local virtual environment.

If system services are unavailable, record the blocker and the command output
rather than treating the experiment as validated.
