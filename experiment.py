"""Experiment entry point and condition selection for the airdrop game."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

import psynet.experiment
from dallinger.config import get_config
from dallinger.experiment import experiment_route
from dominate import tags
from flask import abort, request
from psynet.consent import NoConsent
from psynet.db import with_transaction
from psynet.export.database import copy_database_to_csv_dir
from psynet.page import InfoPage
from psynet.participant import Participant
from psynet.sync import SimpleGrouper
from psynet.timeline import PageMaker, Timeline
from psynet.trial.static import StaticTrialMaker
from pydantic import ValidationError
from sqlalchemy.orm.exc import NoResultFound

from . import driving_bots, exit_survey, game, lobby, policy_advice, practice, recaptcha, tutorial
from .analysis import bot_position  # noqa: F401 (register the table for PsyNet)
from .hybrid_consent import hybrid_consent

EXPERIMENT_CONDITION = "social"
ADVICE_MODE = "individualistic"  # "none", "collective", or "individualistic"
HUMAN_COUNT = None  # Live humans plus replay tracks; None keeps the mode default.
BOT_COUNT = 0
BOT_ALGORITHM = "individualistic"  # "collective" or "individualistic"
ENABLE_TUTORIAL_AND_PRACTICE = True  # Disable only for previews; enable for data collection.
ENABLE_HYBRID_CONSENT = False  # Enabled by the Prolific deployment script.
ENABLE_RECAPTCHA = False  # Enabled by the Prolific deployment script.
policy_advice.validate_mode(ADVICE_MODE)
driving_bots.validate_settings(BOT_COUNT, BOT_ALGORITHM, condition=EXPERIMENT_CONDITION)
game.configure_experiment(EXPERIMENT_CONDITION, HUMAN_COUNT)


def _introduction_page() -> InfoPage:
    """Build condition-specific instructions with one sentence per paragraph."""

    condition_paragraph = (
        "Other drivers will also be on the map."
        if game.has_other_human_drivers() or BOT_COUNT > 0
        else "You will play by yourself."
    )

    content = tags.div()
    with content:
        tags.h2("Airdrop collection game")
        tags.p("You will navigate a map and collect airdrops.")
        tags.p("Each airdrop you collect gives you $0.10.")
        tags.p("You will receive hints to help you locate incoming airdrops.")
        tags.p(condition_paragraph)
        if ENABLE_TUTORIAL_AND_PRACTICE:
            tags.p("Click Next to take the tutorial.")
        elif EXPERIMENT_CONDITION == "live":
            tags.p("Click Next to join the waiting room.")
        else:
            tags.p("Click Next to continue.")
        tags.img(
            src="/static/game_screenshot.png",
            alt="The airdrop driving game with its bonus, timer, and map legend.",
            style=(
                "display: block; width: 100%; max-width: 512px; "
                "margin: 1rem auto 0; border: 1px solid #d6dde8; "
                "border-radius: 12px;"
            ),
        )
    return InfoPage(content, time_estimate=10)


def _tutorial_finished_page() -> InfoPage:
    """Confirm that the guided tutorial is over."""

    content = tags.div()
    with content:
        tags.h2("Tutorial finished")
        tags.p("Click Next to start a 30-second solo practice round.")
    return InfoPage(content, time_estimate=5)


class Exp(psynet.experiment.Experiment):
    label = "Airdrop navigation"
    variables_initial_values: ClassVar[dict] = {
        "experiment_condition": EXPERIMENT_CONDITION,
        "advice_mode": ADVICE_MODE,
        "bot_count": BOT_COUNT,
        "bot_algorithm": BOT_ALGORITHM,
        "group_size": game.GROUP_SIZE,
        "canvas_size": game.CANVAS_SIZE,
        "trial_seconds": game.TRIAL_SECONDS,
        "session_trials_per_participant": game.SESSION_TRIALS_PER_PARTICIPANT,
        "send_interval_ms": game.SEND_INTERVAL_MS,
        "draw_interval_ms": game.DRAW_INTERVAL_MS,
        "coin_bonus": game.COIN_BONUS,
        "storm_chaser_track_count": game.REPLAY_TRACK_COUNT,
        "chaser_track_visible_ms": game.CHASER_TRACK_VISIBLE_MS,
        "soft_max_experiment_payment": 1000.0,
        "hard_max_experiment_payment": 1100.0,
        "max_participant_payment": 25.0,
        "soft_max_experiment_payment_email_sent": False,
        "hard_max_experiment_payment_email_sent": False,
    }

    lobby_grouper = SimpleGrouper(
        id_=game.GROUPER_ID,
        group_type=game.GROUP_TYPE,
        initial_group_size=game.GROUP_SIZE,
        batch_size=game.GROUP_SIZE,
        waiting_logic=PageMaker(game.lobby_page, time_estimate=5),
        expected_wait=5,
        max_wait_time=240,
        quorum=game.MIN_GROUP_SIZE,
        start_short_after=170 if EXPERIMENT_CONDITION == "live" else None,
        below_quorum="fail",
    )

    timeline = Timeline(
        hybrid_consent(game.COIN_BONUS) if ENABLE_HYBRID_CONSENT else NoConsent(),
        *([recaptcha.recaptcha_page()] if ENABLE_RECAPTCHA else []),
        _introduction_page(),
        *(
            [
                PageMaker(tutorial.tutorial_page, time_estimate=130),
                _tutorial_finished_page(),
                PageMaker(practice.practice_page, time_estimate=practice.PRACTICE_SECONDS),
            ]
            if ENABLE_TUTORIAL_AND_PRACTICE
            else []
        ),
        lobby_grouper,
        StaticTrialMaker(
            id_="game_worlds",
            trial_class=(
                game.GroupGameTrial if EXPERIMENT_CONDITION == "live" else game.GameTrial
            ),
            nodes=game.get_world_nodes,
            expected_trials_per_participant=game.SESSION_TRIALS_PER_PARTICIPANT,
            max_trials_per_participant=game.SESSION_TRIALS_PER_PARTICIPANT,
            allow_repeated_nodes=False,
            sync_group_type=game.GROUP_TYPE,
            check_performance_at_end=False,
        ),
        PageMaker(
            exit_survey.exit_survey_page, time_estimate=exit_survey.EXIT_SURVEY_SECONDS
        ),
    )

    test_n_bots = game.GROUP_SIZE * ((4 + game.GROUP_SIZE - 1) // game.GROUP_SIZE)
    test_mode = "parallel"

    @classmethod
    def extra_parameters(cls):
        super().extra_parameters()
        recaptcha.register_parameters(get_config())

    @experiment_route("/lobby/presence", methods=["POST"])
    @classmethod
    @with_transaction
    def lobby_presence(cls):
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not isinstance(body.get("unique_id"), str):
            abort(401)
        try:
            participant = cls.get_participant_from_unique_id(body["unique_id"])
        except NoResultFound:
            abort(401)
        if EXPERIMENT_CONDITION != "live":
            return {"active": False, "peers": {}}
        try:
            pose = lobby.LobbyPose.model_validate(body.get("pose"))
        except ValidationError:
            abort(400)
        peers = lobby.exchange_pose(participant, pose)
        return {"active": peers is not None, "peers": peers or {}}

    def test_check_bot(self, bot, **kwargs):
        super().test_check_bot(bot, **kwargs)
        participant = Participant.query.get(bot.id)
        guided = participant.var.get("guided_driving_tutorial")
        practice_answer = participant.var.get(practice.PRACTICE_LABEL)
        if ENABLE_TUTORIAL_AND_PRACTICE:
            assert guided["completed_tutorial"]
            assert guided["completed_steps"] == tutorial.tutorial_steps(
                show_algorithmic_advice=policy_advice.configured_mode(self.var) != "none",
                show_autonomous_car=self.var.get("bot_count", 0) > 0,
            )
            assert practice_answer["completed_practice"]
        else:
            assert guided is None
            assert practice_answer is None
        trials = game.GameTrial.query.filter_by(participant_id=bot.id).all()
        assert len(trials) == game.SESSION_TRIALS_PER_PARTICIPANT
        assert len({trial.answer["world_id"] for trial in trials}) == len(trials)
        for trial in trials:
            answer = trial.answer
            record = trial.live_game
            assert answer["completed_live_canvas"], record.error
            assert answer["experiment_condition"] == EXPERIMENT_CONDITION
            assert answer["participant_id"] == bot.id
            assert answer["world_id"] == trial.definition["world_id"]
            assert answer["final_position"] is not None
            assert game.MIN_GROUP_SIZE <= len(record.participant_ids) <= game.GROUP_SIZE
            assert record.record_complete
            assert record.answer == answer
            assert trial.score == answer["collection_count"]
            assert trial.performance_reward == answer["coin_bonus"]
        assert participant.performance_reward == sum(
            trial.performance_reward for trial in trials
        )
        survey = participant.var.get(exit_survey.EXIT_SURVEY_LABEL)
        assert survey["strategy"]
        if policy_advice.configured_mode(self.var) != "none":
            assert 1 <= survey["advice_usefulness"] <= 5
        else:
            assert "advice_usefulness" not in survey

    def test_check_bots(self, bots):
        super().test_check_bots(bots)
        bot_ids = {bot.id for bot in bots}
        with TemporaryDirectory() as output:
            copy_database_to_csv_dir(
                output,
                ["trial", "sync_group_round", "realtime_session", "realtime_event"],
            )

            def rows(table):
                with (Path(output) / f"{table}.csv").open(newline="") as stream:
                    return list(csv.DictReader(stream))

            rounds = {row["id"]: row for row in rows("sync_group_round")}
            sessions = {row["id"]: row for row in rows("realtime_session")}
            poses = {
                (event["session_id"], int(event["participant_id"]))
                for event in rows("realtime_event")
                if event["event_type"] == "message"
                and event["status"] == "accepted"
                and json.loads(event["payload"])["type"] == "position"
            }
            trials = [
                row
                for row in rows("trial")
                if int(row["participant_id"]) in bot_ids and row["sync_group_round_id"]
            ]
            assert len(trials) == len(bots) * game.SESSION_TRIALS_PER_PARTICIPANT
            for trial in trials:
                session = sessions[rounds[trial["sync_group_round_id"]]["live_game_id"]]
                outcome = json.loads(session["outcome"])
                answer = json.loads(trial["answer"])
                participant_id = int(trial["participant_id"])
                seat = outcome["participant_ids"].index(participant_id)
                assert (session["id"], participant_id) in poses
                assert answer["world_id"] == outcome["world_id"]
                assert answer["participant_id"] == participant_id
                assert answer["final_position"] == outcome["final_positions"][seat]
                assert answer["collected_coin_ids"] == [
                    entry["coin_id"] for entry in outcome["collections"][seat]
                ]
                assert (
                    float(trial["score"])
                    == answer["collection_count"]
                    == len(outcome["collections"][seat])
                )
                assert (
                    float(trial["performance_reward"])
                    == answer["coin_bonus"]
                    == round(
                        sum(entry["bonus"] for entry in outcome["collections"][seat]),
                        2,
                    )
                )
