# Shared Canvas

A 3D airdrop navigation experiment. Scored rounds use PsyNet Live Games on
Dallinger's real-time engine. Three.js still handles driving, lake collisions
and rendering; the runner controls round time and accepts or rejects awards.
The paired condition keeps a driveable lobby with ephemeral peer presence.

## Repository layout

- `experiment.py` defines the PsyNet experiment.
- `config.txt` contains Dallinger/PsyNet configuration.
- `requirements.txt` pins compatible PsyNet and Dallinger commits.
- `constraints.txt` pins their dependencies for local and Docker installs.
- `Dockerfile` supports PsyNet/Dallinger SSH deployments.
- `test.py` runs the standard PsyNet experiment test through pytest.
- `.github/workflows/test.yml` runs a basic GitHub Actions test suite.
- `.github/workflows/deploy-hotair.yml` can provision EC2 and start a hotair
  debug deployment from a selected branch.
- `deploy.txt` records the default deployment inputs generated for the workflow.
- `.deploy/ssh/` stores the generated OpenSSH Ed25519 EC2 SSH keypair. This
  directory is intentionally ignored by git.
- `AGENTS.md` points to the local PsyNet experiment guidance.

## Local checks

From the repository root with the experiment environment activated and
PostgreSQL and Redis available:

```bash
uv pip install -r constraints.txt
python -m pytest tests/test_lake_geometry.py tests/test_live_game.py tests/test_lobby_presence.py
node --test tests/game_collision.test.js
psynet test local
SHARED_CANVAS_CONDITION=asocial psynet test local
SHARED_CANVAS_CONDITION=live psynet test local
```

`SHARED_CANVAS_CONDITION` selects `social` (default, replay cars), `asocial`
(no other cars), or `live` (paired participants). It must have the same value
in the web and runner processes. For a browser check, launch that condition
with `psynet debug local --legacy --isolated --no-browsers`. With Playwright
installed, run `npx playwright test tests/participant-flow.spec.js` using
the printed single-recruitment URL as `PSYNET_AD_URL`. Set
`SHARED_CANVAS_E2E=1` and the matching `SHARED_CANVAS_CONDITION` in the
Playwright environment to include scored rounds.

## Algorithmic advice

Set `SHOW_ALGORITHMIC_ADVICE = True` in `experiment.py` before starting a new
experiment to display a steering arrow in scored rounds. It is off by default
and does not change driving controls or payouts. The arrow shifts from green
to yellow, orange, and red as your heading turns away from the target.
The runner updates private targets every five minutes of weather time from
currently issued warnings and live participant positions. Prerecorded cars are
not inputs. The collective incentive policy (`lambda_fit = 0`) in
`models/joint_advice.json` was fitted with five cars; the experiment uses the
same parameters to advise its one or two active seats.

## Scored-round exports

Join `trial.sync_group_round_id` → `sync_group_round.id` and
`sync_group_round.live_game_id` → `realtime_session.id`. Use the session's
`outcome.participant_ids` to map seats to the participant IDs in trial rows.
`outcome.collections` and `outcome.final_positions` are in seat order. The
final position is the last pose received by the runner, or null if none was
received. Each trial's answer keeps its condition, world, session label,
collection IDs/count, final pose, bonus and completion status. The native
game reward is reflected in `trial.performance_reward`; the trial does not
pay a second bonus.

`realtime_event.session_id` links raw pose and collect messages, their
acceptance or rejection status, accepted `airdrop_collected` moments and
checkpoints to the game. Count awards from the outcome or the accepted
moments, not from all attempts. The pre-match lobby's poses are not exported.

## Hotair debug deployment

The generated `Deploy hotair debug experiment` GitHub Actions workflow can be
run manually from the Actions tab. It accepts a branch, tag, or commit SHA to
deploy, plus deployment parameters pre-filled from `deploy.txt`.

Before running it, configure GitHub secrets or repository/environment variables
for AWS:

- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `AWS_SESSION_TOKEN` if your AWS credentials require one

`psynet-github create` generates a unique OpenSSH Ed25519 EC2 SSH keypair under
`.deploy/ssh/` and, when it creates the GitHub repository, copies the private
key into the `EC2_SSH_PRIVATE_KEY` GitHub Actions secret.
The generated Docker deployment configuration uses GitHub Container Registry at
`ghcr.io/lucasgautheron/shared-canvas/psynet-experiment-images`.
It also configures `DALLINGER_DASHBOARD_USER` and
`DALLINGER_DASHBOARD_PASSWORD` as GitHub Actions secrets, defaulting to
`admin` / `admin`.
It also installs a local `.git/hooks/pre-commit` hook that rejects staged files
containing private-key PEM/OpenSSH markers.

If this repository was created with:

```bash
psynet-github create lucasgautheron/shared-canvas --set-aws-secrets
```

then `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and optional
`AWS_SESSION_TOKEN` were copied from the selected local AWS profile into GitHub
Actions secrets during repository creation.

The workflow checks whether the configured EC2 server already exists, provisions
it with `dallinger ec2 provision` if needed, attempts to stop an existing debug
app with `psynet destroy ssh`, and starts a fresh run with `psynet debug ssh`.

If an existing EC2 server rejects SSH authentication, it was probably
provisioned with a different private key than the current `EC2_SSH_PRIVATE_KEY`
secret. In that case, this workflow intentionally terminates the existing EC2
instance directly, waits for termination, and provisions a fresh server with the
configured key.
Before provisioning, the workflow also deletes any existing AWS EC2 key pair
with the configured `ssh_key_name` so Dallinger can import the public key that
matches `EC2_SSH_PRIVATE_KEY`.
