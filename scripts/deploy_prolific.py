#!/usr/bin/env python3
"""Deploy Shared Canvas to Prolific. Publication requires an explicit flag."""

import argparse
import configparser
import json
import os
import re
import shlex
import subprocess
from contextlib import contextmanager
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
GROUP_SIZE = 4
DEFAULT_MINUTES = 20  # psynet estimate: 19 min 32 sec for the live Prolific timeline.
SERVER = "lucas-sync.cap-experiments.com"
PROLIFIC_WORKSPACE = "6933385e4f0b654aaeb3e1cb"  # Cornell
PROLIFIC_PROJECT = "69aef5259eda5606599e6989"  # Lucas, in Cornell
GAME_SETTINGS = {
    "EXPERIMENT_CONDITION": "live",
    "HUMAN_COUNT": GROUP_SIZE,
    "BOT_COUNT": 0,
    "ENABLE_TUTORIAL_AND_PRACTICE": True,
    "ENABLE_HYBRID_CONSENT": True,
    "ENABLE_RECAPTCHA": True,
}
# The current Prolific filters use an AND across this list.
FILTERS = [
    {"filter_id": "current-country-of-residence", "selected_values": ["1"]},  # US
    {"filter_id": "first-language", "selected_values": ["18"]},  # English
]
USER_CONFIG_KEYS = {
    "aws_access_key_id", "aws_secret_access_key", "aws_region", "aws_session_token",
    "contact_email_on_error", "dallinger_email_address", "dashboard_user",
    "dashboard_password", "server_pem", "prolific_api_token",
    "recaptcha_site_key", "recaptcha_secret_key", "recaptcha_min_score",
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--participants", type=int, required=True, help="Available places")
    parser.add_argument(
        "--minutes", type=int, default=DEFAULT_MINUTES,
        help=f"Estimated duration (default: {DEFAULT_MINUTES})",
    )
    parser.add_argument(
        "--screen-out-slots", type=int,
        help="Cap on paid unsuccessful exits (default: same as --participants)",
    )
    parser.add_argument("--server", default=SERVER, help="Registered Dallinger SSH server")
    parser.add_argument(
        "--app", default="lucas-airdrops-1",
        help="SSH app and Prolific internal name, in the form lucas-airdrops-N (default: %(default)s)",
    )
    parser.add_argument("--ref", default="HEAD", help="Git commit, branch, or tag to stage")
    parser.add_argument("--deploy", action="store_true", help="Deploy and create an unpublished draft")
    parser.add_argument("--publish", action="store_true", help="Publish the study during --deploy")
    args = parser.parse_args(argv)
    if args.publish and not args.deploy:
        parser.error("--publish requires --deploy")
    if args.participants < GROUP_SIZE or args.participants % GROUP_SIZE:
        parser.error(f"--participants must be a positive multiple of {GROUP_SIZE}")
    if args.minutes <= 12:
        parser.error("--minutes must include time beyond the 12 minutes of scored gameplay")
    if args.screen_out_slots is None:
        args.screen_out_slots = args.participants
    if args.screen_out_slots <= 0:
        parser.error("--screen-out-slots must be positive")
    if len(args.app) > 63 or not re.fullmatch(r"lucas-airdrops-[1-9][0-9]*", args.app):
        parser.error("--app must be a DNS label of the form lucas-airdrops-N (N = 1, 2, ...)")
    return args


@contextmanager
def snapshot(path, ref):
    commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"],
        cwd=ROOT, text=True,
    ).strip()
    subprocess.run(["git", "worktree", "add", "--detach", path, commit], cwd=ROOT, check=True)
    try:
        yield commit
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", path], cwd=ROOT, check=True)


def stage_study(source, args):
    for path in (
        "hybrid_consent.py", "templates/hybrid_consent.html",
        "recaptcha.py", "static/js/recaptcha.js",
    ):
        if not (source / path).is_file():
            raise ValueError(f"Selected Git ref is missing {path}; use a ref containing it")

    experiment = source / "experiment.py"
    text = experiment.read_text(encoding="utf-8")
    for name, value in GAME_SETTINGS.items():
        text, matches = re.subn(rf"^{name} = .+$", f"{name} = {value!r}", text, flags=re.M)
        if matches != 1:
            raise ValueError(f"Expected exactly one top-level assignment to {name} in experiment.py")
    experiment.write_text(text, encoding="utf-8")

    config_path = source / "config.txt"
    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")
    for section in config.values():
        section.pop("docker_image_name", None)  # Build from the staged source.
    base_payment = Decimal(config["Config"]["wage_per_hour"]) * args.minutes / 60
    # Round up to cents so the advertised rate is never below the configured wage.
    cents = int((base_payment * 100).to_integral_value(rounding=ROUND_CEILING))
    request = {
        "internal_name": args.app,
        "filters": FILTERS,
        "device_compatibility": ["desktop"],
        "reward": cents,  # Dallinger otherwise truncates float(base_payment) * 100.
    }
    config["Config"].update({
        "title": f"Car-driving game (about {args.minutes} minutes)",
        "description": "Drive a car around a 3D map to collect airdrops",
        "recruiter": "prolific",
        "initial_recruitment_size": str(args.participants),
    })
    config["Prolific"].update({
        "prolific_workspace": PROLIFIC_WORKSPACE,
        "prolific_project": PROLIFIC_PROJECT,
        "publish_experiment": "true" if args.publish else "false",
        "auto_recruit": "false",
        "base_payment": f"{Decimal(cents) / 100:.2f}",
        "prolific_estimated_completion_minutes": str(args.minutes),
        "prolific_is_custom_screening": "false",
        "prolific_pay_unsuccessful": "true",
        "prolific_screen_out_slots": str(args.screen_out_slots),
        "prolific_unsuccessful_base_payment": "0.25",
        "prolific_recruitment_config": json.dumps(request),
    })
    with config_path.open("w", encoding="utf-8") as stream:
        config.write(stream)
    return config


def deploy_environment(home, config):
    """Keep local credentials out of the source tree and ignore unrelated config keys."""
    original = Path.home()
    original_config = configparser.ConfigParser(interpolation=None)
    original_config.read(original / ".dallingerconfig", encoding="utf-8")
    values = {
        key: str(Path(value).expanduser().resolve()) if key == "server_pem" else value
        for section in original_config.sections()
        for key, value in original_config.items(section)
        if key in USER_CONFIG_KEYS
    }
    env = os.environ.copy()
    for key in (
        "prolific_api_token", "recaptcha_site_key", "recaptcha_secret_key",
    ):
        token_alias = env.get("PROLIFIC_RESEARCHER_API_TOKEN") if key == "prolific_api_token" else None
        if not (env.get(key) or token_alias or values.get(key)):
            raise ValueError(f"Set {key} in ~/.dallingerconfig or the environment before deploying")

    home.mkdir(mode=0o700)
    private_config = configparser.ConfigParser(interpolation=None)
    private_config["Parameters"] = values
    config_path = home / ".dallingerconfig"
    config_path.touch(mode=0o600)
    with config_path.open("w", encoding="utf-8") as stream:
        private_config.write(stream)
    # Keep SSH/registry access and let PsyNet save launch records in the real home.
    (original / "psynet-data").mkdir(exist_ok=True)
    for name in (".dallinger", ".ssh", ".aws", ".config", "psynet-data"):
        if (original / name).exists():
            (home / name).symlink_to(original / name)
    for section in config.values():
        for key in section:
            env.pop(key, None)  # Dallinger environment overrides config.txt
    env.pop("docker_image_name", None)
    env.update(HOME=str(home))
    env.setdefault("DOCKER_CONFIG", str(original / ".docker"))
    env.setdefault("GIT_CONFIG_GLOBAL", str(original / ".gitconfig"))
    return env


def main(argv=None):
    args = parse_args(argv)
    psynet = ROOT / ".venv/bin/psynet"
    command = [str(psynet), "deploy", "ssh", "--server", args.server, "--app", args.app]
    with TemporaryDirectory(prefix="shared-canvas-prolific-") as directory:
        root = Path(directory)
        source = root / "source"
        with snapshot(source, args.ref) as commit:
            config = stage_study(source, args)
            settings = config["Prolific"]
            print(f"Source: {commit}")
            print(f"Live groups target {GROUP_SIZE} players; "
                  "no bots; tutorial and practice enabled.")
            print("Consent: Cornell Human–AI Hybrid MAIN form, followed by reCAPTCHA v3.")
            print("Prolific destination: Cornell / Lucas.")
            print(f"Prolific internal study name: {args.app}")
            print("Eligibility: currently resides in the United States AND first language is English.")
            print(f"{args.participants} places, {args.minutes} minutes, ${settings['base_payment']} base pay.")
            print(f"Up to {args.screen_out_slots} unsuccessful exits at $0.25 each, plus any top-ups.")
            visibility = "Publish on launch" if args.publish else "Unpublished draft"
            print(f"{visibility}; automatic recruitment top-ups disabled.\n{shlex.join(command)}", flush=True)
            if args.deploy:
                subprocess.run(command, cwd=source, env=deploy_environment(root / "home", config), check=True)
            else:
                print("Dry run: no app deployed and no Prolific study created.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"Deployment failed: {error}") from None
