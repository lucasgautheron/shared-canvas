"""Scoring, viewer isolation, and lifecycle checks without a running server."""

import importlib
import sys
from pathlib import Path

import pytest
from psynet.live_game import FINISHED, PLAYERS_LEFT, TOO_FEW_READY, Reject
from psynet.live_game.testing import LocalGame

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
canvas = importlib.import_module(f"{ROOT.name}.game")


@pytest.fixture
def game():
    return LocalGame(
        canvas.PairedCanvasGame,
        players=2,
        settings={
            "condition": "live",
            "world": {
                "seed": 51,
                "canvas_size": 640,
                "world_id": "test-world",
                "session_label": "test-session",
                "reward_targets": [
                    {
                        "id": "test-target",
                        "x": 20,
                        "y": 20,
                        "line": [[20, 20], [40, 20]],
                        "radius": 4,
                        "start_ms": 1000,
                        "end_ms": 2000,
                    }
                ],
            },
        },
    )


def collect(**overrides):
    return canvas.Collect(
        **{
            "coin_id": "test-target",
            "x": 38,
            "y": 21,
            "client_time": 3000,
            "game_time_ms": 1500,
            **overrides,
        }
    )


def test_collection_is_per_player_and_private(game):
    game.send(0, collect(), now=1.5)
    with pytest.raises(Reject, match="already_awarded"):
        game.send(0, collect(), now=1.5)
    assert game.view(0)["collected_coin_ids"] == ["test-target"]
    partner_view = game.view(1)
    assert partner_view["collected_coin_ids"] == []
    assert partner_view["bonus"] == 0
    assert "targets" not in partner_view
    assert "participant_ids" not in partner_view["psynet"]
    game.send(1, collect(), now=1.5)
    outcome = game.outcome()
    for player in range(2):
        answer = game.answer(player)
        assert answer["world_id"] == "test-world"
        assert answer["collection_count"] == 1
        assert answer["collected_public_coin_ids"] == ["coin-1"]
        assert (
            game.game.performance_reward(outcome, FINISHED, player)
            == answer["coin_bonus"]
            == 0.10
        )


@pytest.mark.parametrize(
    "now,fields,reason",
    [
        (1.5, {"coin_id": "missing"}, "unknown_hidden_coin"),
        (1.5, {"y": 25}, "too_far"),
        (1.5, {"game_time_ms": 749}, "not_available"),
        (3, {}, "not_available"),
        (2.751, {"game_time_ms": 2500}, "not_available"),
    ],
)
def test_rejected_collection_does_not_change_results(game, now, fields, reason):
    with pytest.raises(Reject, match=reason):
        game.send(0, collect(**fields), now=now)
    assert game.answer(0)["coin_bonus"] == 0


def test_collection_accepts_bounded_delivery_delay(game):
    game.send(0, collect(game_time_ms=2000), now=2.75)
    assert game.answer(0)["coin_bonus"] == 0.10


def test_reconnect_resumes_last_pose_and_timeout_does_not_restart_the_game(game):
    position = canvas.Position(
        x=101,
        y=102,
        vx=-1,
        vy=0,
        heading=0,
        speed=-1,
        client_time=1500,
        game_time_ms=1500,
    )
    game.send(0, position, now=1.5)
    game.send(0, collect(), now=1.5)
    game.leave(0, now=2)
    game.join(0, now=3)
    with pytest.raises(Reject, match="stale_position"):
        game.send(0, position.model_copy(update={"x": 201}), now=3.1)
    assert game.view(0)["players"]["0"]["speed"] == -1
    assert game.view(1)["players"]["0"]["x"] == 101
    assert game.view(0)["bonus"] == 0.10
    game.tick(canvas.TRIAL_SECONDS)
    assert game.is_over()
    assert game.end_reason() == FINISHED
    assert game.answer(0)["final_position"] == {"x": 101, "y": 102, "vx": -1, "vy": 0}


def test_incomplete_round_records_only_earned_bonus(game):
    assert not game.answer(0, TOO_FEW_READY)["completed_live_canvas"]
    assert game.answer(0, TOO_FEW_READY)["final_position"] is None
    game.send(0, collect(), now=1.5)
    game.leave(1, now=2)
    game.tick(2 + game.game.away_timeout + 0.01)
    assert game.is_over()
    assert game.end_reason() == PLAYERS_LEFT
    assert game.answer(0, PLAYERS_LEFT)["coin_bonus"] == 0.10
    assert not game.answer(0, PLAYERS_LEFT)["completed_live_canvas"]
