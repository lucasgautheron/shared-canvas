# Shared Canvas

A 3D airdrop navigation experiment. Scored rounds use PsyNet Live Games on
Dallinger's real-time engine. Three.js still handles driving, lake collisions
and rendering; the runner controls round time and accepts or rejects awards.
Multi-human sessions keep a driveable lobby with ephemeral peer presence.

After the guided tutorial, each driver gets a separate, unscored 30-second
practice round before matchmaking. The practice reuses the 3D driving view
and overview map. At 4 seconds a possible landing zone appears 60° to the
right of the driver's current heading. At 11 seconds a separate likely landing
zone appears in red farther along that same bearing, and at 19 seconds an
airdrop appears inside it. The practice collection is
recorded separately and never changes the bonus.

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
```

Set `EXPERIMENT_CONDITION` in `experiment.py` before starting the server or
running `psynet test local`: `social` (default, replay cars), `asocial`
(no other cars), or `live` (live participants without replay cars).

`HUMAN_COUNT` is the total of live human seats (including you) and replay
tracks. It does not include bots.

- `asocial`: one live human, no replays or bots.
- `social`: one live human. `HUMAN_COUNT` (1–17) includes that player,
  so `HUMAN_COUNT = 5` allows up to four replay tracks. Tracks appear
  only when their recordings are active.
- `live`: `HUMAN_COUNT` sets the target number of live seats (2–6, default 2);
  no replays. If the full group hasn't formed after 170 seconds, it starts
  with whoever is waiting, even one driver. The lobby timeout remains 240 seconds.

Leaving `HUMAN_COUNT = None` in social mode keeps the default limit of 16
replay tracks. In live rounds, once every driver's game page is ready, a
short "Get ready" pause and a shared five-second countdown run before the
three-minute scored clock starts.

Each group plays four different scored weather episodes. The scored catalog in
`session_worlds.py` uses one archive cut per episode and rejects reused source
report IDs. Cuts `05` and `06` overlap `02` and `01`, respectively; they remain
on disk so earlier pilot exports can still be replayed.

`ENABLE_TUTORIAL_AND_PRACTICE` in `experiment.py` defaults to `True`. Set it
to `False` to skip both in a preview, and keep it enabled for data collection.

For a browser check, run `psynet debug local --legacy --isolated --no-browsers`.
With Playwright installed, run `npx playwright test tests/participant-flow.spec.js`
using the printed single-recruitment URL as `PSYNET_AD_URL`. To include scored
rounds, set `SHARED_CANVAS_E2E=1` and set `SHARED_CANVAS_CONDITION` to the
matching condition for Playwright. This variable selects tests only; it does
not configure the experiment. If the server uses a non-default count, set
`SHARED_CANVAS_E2E_HUMAN_COUNT` to the server's `HUMAN_COUNT`. Use one browser
profile or context per live seat.
For a countdown-only smoke test on a live preview with
`ENABLE_TUTORIAL_AND_PRACTICE = False`, set `SHARED_CANVAS_COUNTDOWN_E2E=1`
and filter with `-g "live countdown"`.

## Algorithmic advice

Set `ADVICE_MODE` in `experiment.py` for a new experiment:

- `"none"`: no steering arrow or advice practice.
- `"collective"`: give less credit when multiple live cars cover the same opportunity.
- `"individualistic"` (default): score each live car’s coverage without penalizing overlap.

Both enabled modes add the same tutorial step with a fixed practice
waypoint. The arrow shifts from green to yellow, orange, and red as your
heading turns away from the target.
The runner updates private targets every five minutes of weather time from
currently issued warnings, the latest causal forecast, and live participant
positions. Both enabled modes use `reachable_interval_v1` and the same
frozen forecast weight (`rho = 0.25`, inherited from the collective fit
at `lambda_fit = 0`). Only the coverage objective changes: `alpha = 0`
is collective and `alpha = 1` is individualistic. With one live seat the
modes give the same advice because there is no overlap with another live
car. Prerecorded cars are not inputs. Controls and payouts are unchanged.

Scored-round answers and outcomes record `advice_mode`. Enabled outcomes
also record the model version, `rho`, and `alpha`.

`models/reachable_advice_v1/` contains the private forecast tables for the
bundled round windows and a manifest with the frozen model parameters.
The runner retrieves the most recent issued table, then runs the NumPy
dispatcher; it does not run PyTorch or serve the tables to the browser.
Without a usable forecast it uses the same dispatcher's current-warning
term. To refresh after changing the weather archives, run
`python -m simulations.policy.export_reachable_advice ~/Documents/shared-canvas`
from the tornado analysis repository using its model environment and this
experiment's `.venv` for archive parsing. The export also refreshes the
shared `reachable_dispatch.py` inference source.

## Driving bots

Set `BOT_COUNT` (0–8, default 0) and `BOT_ALGORITHM` in `experiment.py`.
`BOT_COUNT` must be zero in `asocial` mode. These settings are independent
of `ADVICE_MODE`. `"individualistic"` lets
each bot optimize its own coverage; `"collective"` accounts for overlap
among bots. The two algorithms are equivalent for one bot.

With bots enabled, the tutorial demonstrates a white car with a roof camera
after introducing other drivers. In scored rounds these cars drive alongside
replay cars or human partners. Their white map markers are grouped under `Others`
legend. They use the server's causal forecast and the
same speed and airdrop rules as human drivers. A bot's collection does
not remove an airdrop for anyone else or change a participant's payout.
The round outcome stores their scores, collections, and final poses in
`driving_bots`; the human seat arrays are unchanged.

For browser tests against a local preview with driving bots enabled, set
`SHARED_CANVAS_E2E_BOT_COUNT` to the server's `BOT_COUNT` and
`SHARED_CANVAS_CONDITION` to its experiment condition. To run only the
bot-specific tutorial and scored-round test, use
`--grep 'roof-camera cars'` with the Playwright command above.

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

Every valid pickup counts toward the score. For human participants, a pickup
less than five seconds of scored game time after their last paid pickup still
appears in the ledger with `bonus: 0` and `bonus_on_cooldown: true`. It does
not restart the cooldown. Practice and autonomous-car scores are unchanged.

`realtime_event.session_id` links raw pose and collect messages, their
acceptance or rejection status, accepted `airdrop_collected` moments and
checkpoints to the game. Count pickups from the outcome or the accepted
moments, not from all attempts. The pre-match lobby's poses are not exported.
In live rounds, the native session clock includes the "Get ready" pause and countdown.
The `game_time_ms` values in pose and collection messages count from Go.

See [Scored-round GIFs](analysis/README.md) to replay every round in a database
export over the policy simulations' geographic basemap.

## Live Prolific deployment

From the repository root, with the experiment `.venv` installed:

```bash
# Example launch size. Without --deploy, this only previews the configuration.
python3 scripts/deploy_prolific.py --participants 8
python3 scripts/deploy_prolific.py --participants 8 --deploy
```

The script stages `HEAD` (or `--ref`) in a temporary Git worktree, so use a commit
that includes the hybrid consent and reCAPTCHA files. It sets live groups
targeting four humans (minimum one after 170 seconds), zero autonomous cars,
and enables the tutorial and practice.
It preserves the selected commit's advice mode. The production app defaults
to `lucas-airdrops-1` on the registered SSH server `lucas-sync.cap-experiments.com`.
Use `--server` to select a different server.
It does not update the Hotair preview, provision a server, or include local
exports or untracked files. The script always uses the **Lucas** project in the
**Cornell** Prolific workspace. The deploy step requires the usual Docker and SSH
access, plus a `prolific_api_token` with access to that project in your environment
or `~/.dallingerconfig`. Run `--deploy` in a terminal:
PsyNet asks you to confirm its development pin and the staged settings changes.
Set `recaptcha_site_key` and `recaptcha_secret_key` in the same place, using
a reCAPTCHA v3 key registered for the production hostname
(`lucas-airdrops-1.lucas-sync.cap-experiments.com` by default).
`recaptcha_min_score` is optional and defaults to `0.5`.

Prolific applies both filters: **current country of residence = United States**
and **first language = English**. The game requires a desktop or laptop.
Set the number of places with `--participants` (a multiple of four). `--minutes`
defaults to 20, rounded up from the live timeline's `psynet estimate` of 19 min
32 sec. At the configured $12/hour this gives $4.00 in fixed base pay. Recheck
the estimate if the timeline changes. `--screen-out-slots` caps paid unsuccessful
exits and defaults to the number of places; their fixed payment is $0.25 plus
any PsyNet top-up.
Release participants together so they can form groups before the lobby times out.

`--deploy` creates an **unpublished Prolific draft** by default. Add `--publish`
to open paid recruitment immediately. The Prolific internal study name matches
`--app`. For the next study, use `--app lucas-airdrops-2`, then increment the
number for each subsequent study. The participant link for study 2 uses
`lucas-airdrops-2.lucas-sync.cap-experiments.com` on the default server.
The public listing describes a driving game where participants collect airdrops.
Before gameplay, Prolific
participants see the MAIN Human–AI Hybrid consent from AI Delegation
(Cornell IRB0149930), with this study's duration, base pay, and airdrop bonus.
Declining ends the session. Accepting leads to the invisible reCAPTCHA check,
before the game introduction. Generic and Hotair previews retain their existing
flow. Review the draft, budget, and deployed flow before publishing on Prolific.
Automatic recruitment top-ups are disabled.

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
