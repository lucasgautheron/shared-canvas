"""Scoring, viewer isolation, and lifecycle checks without a running server."""

import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from psynet.live_game import FINISHED, PLAYERS_LEFT, TOO_FEW_READY, Reject
from psynet.live_game.testing import LocalGame

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
canvas = importlib.import_module(f"{ROOT.name}.game")
GO = canvas.GroupCanvasGame.start_delay_seconds


def group_game(start=True):
    return LocalGame(
        canvas.GroupCanvasGame,
        players=2,
        start=start,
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


@pytest.fixture
def game():
    return group_game()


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
    game.send(0, collect(), now=GO + 1.5)
    with pytest.raises(Reject, match="already_awarded"):
        game.send(0, collect(), now=GO + 1.5)
    assert game.view(0)["collected_coin_ids"] == ["test-target"]
    partner_view = game.view(1)
    assert partner_view["collected_coin_ids"] == []
    assert partner_view["bonus"] == 0
    assert "targets" not in partner_view
    assert "advice_target" not in partner_view
    assert "participant_ids" not in partner_view["psynet"]
    game.send(1, collect(), now=GO + 1.5)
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


@pytest.mark.parametrize("legacy_checkpoint", [False, True])
def test_bonus_cooldown_keeps_valid_collections_in_the_score(game, legacy_checkpoint):
    original = game.state["targets"]["test-target"]
    for coin_id in ("fast", "exactly-five-seconds"):
        game.state["targets"][coin_id] = {**original, "id": coin_id, "end_ms": 20000}
    game.send(0, collect(), now=GO + 1.5)
    if legacy_checkpoint:
        del game.state["bonuses"]
    game.state = json.loads(json.dumps(game.state))

    # The browser clock is still within its grace window but would pay this early.
    fast = collect(coin_id="fast", game_time_ms=6600)
    game.send(0, fast, now=GO + 6.49)
    assert game.view(0)["collected_coin_ids"] == ["test-target", "fast"]
    assert game.view(0)["bonus"] == 0.10
    game.send(1, fast, now=GO + 6.49)
    assert game.view(1)["bonus"] == 0.10

    # The unpaid collection did not restart the cooldown.
    game.send(
        0, collect(coin_id="exactly-five-seconds", game_time_ms=6400), now=GO + 6.5
    )
    with pytest.raises(Reject, match="already_awarded"):
        game.send(0, collect(coin_id="fast", game_time_ms=12000), now=GO + 12)

    entries = game.outcome()["collections"][0]
    assert [entry["bonus"] for entry in entries] == [0.10, 0.0, 0.10]
    assert [entry["bonus_on_cooldown"] for entry in entries] == [False, True, False]
    assert game.answer(0)["collection_count"] == 3
    assert game.answer(0)["coin_bonus"] == game.view(0)["bonus"] == 0.20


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
        game.send(0, collect(**fields), now=GO + now)
    assert game.answer(0)["coin_bonus"] == 0


def test_collection_accepts_bounded_delivery_delay(game):
    game.send(0, collect(game_time_ms=2000), now=GO + 2.75)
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
    game.send(0, position, now=GO + 1.5)
    game.send(0, collect(), now=GO + 1.5)
    game.leave(0, now=GO + 2)
    game.join(0, now=GO + 3)
    with pytest.raises(Reject, match="stale_position"):
        game.send(0, position.model_copy(update={"x": 201}), now=GO + 3.1)
    assert game.view(0)["players"]["0"]["speed"] == -1
    assert game.view(1)["players"]["0"]["x"] == 101
    assert game.view(0)["bonus"] == 0.10
    game.tick(GO + canvas.TRIAL_SECONDS)
    assert game.is_over()
    assert game.end_reason() == FINISHED
    assert game.answer(0)["final_position"] == {"x": 101, "y": 102, "vx": -1, "vy": 0}


def test_incomplete_round_records_only_earned_bonus(monkeypatch):
    monkeypatch.setattr(canvas.GroupCanvasGame, "min_players", 2)
    game = group_game()
    assert not game.answer(0, TOO_FEW_READY)["completed_live_canvas"]
    assert game.answer(0, TOO_FEW_READY)["final_position"] is None
    game.send(0, collect(), now=GO + 1.5)
    game.leave(1, now=GO + 2)
    game.tick(GO + 2 + game.game.away_timeout + 0.01)
    assert game.is_over()
    assert game.end_reason() == PLAYERS_LEFT
    assert game.answer(0, PLAYERS_LEFT)["coin_bonus"] == 0.10


def test_pair_can_finish_after_one_driver_leaves(game):
    game.leave(1, now=GO + 2)
    game.tick(GO + 2 + game.game.away_timeout + 0.01)
    assert not game.is_over()
    game.tick(GO + canvas.TRIAL_SECONDS)
    assert game.end_reason() == FINISHED
    assert not game.answer(0, PLAYERS_LEFT)["completed_live_canvas"]


def test_live_countdown_starts_on_last_ready_and_preserves_scored_duration():
    game = group_game(start=False)
    ready = {"type": "psynet_ready", "message": {}}
    game.send(0, ready, now=1)
    assert game.view(0)["psynet"]["started_at"] is None
    with pytest.raises(Reject, match="hasn't started"):
        game.send(0, collect(), now=2)
    game.send(1, ready, now=3)
    assert game.view(0)["psynet"]["started_at"] == game.view(1)["psynet"]["started_at"] == 3

    # LocalGame uses seconds relative to PsyNet's start from here on.
    assert GO - canvas.LIVE_START_BUFFER_SECONDS == 5
    before = game.view(0)["players"]
    assert game.bot(0, now=GO - 0.1) is None
    position = game.bot(0, now=GO)
    assert position["message"]["game_time_ms"] == 0
    for action in (position, collect()):
        with pytest.raises(Reject, match="countdown_in_progress"):
            game.send(0, action, now=GO - 0.1)
    assert game.view(1)["players"] == before
    assert game.view(0)["bonus"] == 0
    game.send(0, position, now=GO)
    assert game.view(1)["players"]["0"]["revision"] == before["0"]["revision"] + 1
    game.tick(GO + canvas.TRIAL_SECONDS - 0.1)
    assert not game.is_over()
    game.tick(GO + canvas.TRIAL_SECONDS)
    assert game.end_reason() == FINISHED


def driving_game(
    *,
    condition="social",
    humans=None,
    count=2,
    algorithm="individualistic",
    obstacles=(),
    targets=(),
    start=True,
):
    if humans is None:
        humans, _ = canvas.human_driver_counts(condition)
    return LocalGame(
        canvas.GroupCanvasGame if condition == "live" else canvas.CanvasGame,
        players=humans,
        start=start,
        settings={
            "condition": condition,
            "bot_count": count,
            "bot_algorithm": algorithm,
            "advice_mode": "none",
            "world": {
                "seed": 51,
                "world_id": "test-world",
                "session_label": "test-session",
                "canvas_size": 640,
                "projection": {
                    "lat_min": 34.0,
                    "lat_max": 36.0,
                    "lng_min": -98.0,
                    "lng_max": -96.0,
                    "scale": 100.0,
                },
                "trial_seconds": 300,
                "raw_time_min_ms": 1_000_000,
                "raw_time_max_ms": 1_000_000 + 6 * 3_600_000,
                "max_player_speed": 20,
                "spawn_points": [{"x": x, "y": 320} for x in (296, 320, 344, 368)],
                "lake_obstacles": list(obstacles),
                "reward_targets": list(targets),
            },
        },
    )


@pytest.mark.parametrize("condition", ["social", "live"])
def test_driving_bots_appear_as_other_drivers_without_occupying_human_seats(condition):
    base = driving_game(condition=condition, count=0)
    game = driving_game(condition=condition)
    assert "driving_bots" not in base.outcome()
    assert game.state["players"] == base.state["players"]
    before = game.view(0)["players"]
    human_poses = base.view(0)["players"]
    assert len(before) == len(human_poses) + 2
    assert {key: before[key] for key in human_poses} == human_poses
    for key in before.keys() - human_poses.keys():
        assert before[key].keys() == before["0"].keys() | {"vehicle_model"}
        assert before[key]["vehicle_model"] == "roof_camera"
        assert before[key]["label"] == "Other driver"
    assert game.outcome()["participant_ids"] == base.outcome()["participant_ids"]
    assert game.answer(0) == base.answer(0)
    assert "advice_target" not in game.view(0)
    if condition == "live":
        assert game.view(1)["players"] == before


def test_asocial_rejects_bots_and_only_shows_the_participant():
    with pytest.raises(AssertionError, match="BOT_COUNT must be 0 in asocial mode"):
        driving_game(condition="asocial", count=1)
    game = driving_game(condition="asocial", count=0)
    assert set(game.view(0)["players"]) == {"0"}
    assert "driving_bots" not in game.outcome()


@pytest.mark.parametrize(
    ("condition", "count", "expected"),
    [
        ("asocial", None, (1, 0)),
        ("social", None, (1, 16)),
        ("live", None, (2, 0)),
        ("live", 5, (5, 0)),
        ("social", 5, (1, 4)),
        ("social", 1, (1, 0)),
        ("social", 17, (1, 16)),
    ],
)
def test_human_count_resolves_to_live_seats_or_replay_tracks(condition, count, expected):
    assert canvas.human_driver_counts(condition, count) == expected


@pytest.mark.parametrize(
    ("condition", "count"),
    [
        ("asocial", 2),
        ("live", 1),
        ("social", True),
        ("social", 0),
        ("live", 7),
        ("social", 18),
    ],
)
def test_incompatible_human_group_sizes_are_rejected(condition, count):
    with pytest.raises(ValueError, match="HUMAN_COUNT"):
        canvas.human_driver_counts(condition, count)


@pytest.mark.parametrize("target", [2, 4, 6])
def test_live_game_accepts_any_group_size_up_to_the_target(monkeypatch, target):
    for setting in ("EXPERIMENT_CONDITION", "GROUP_SIZE", "REPLAY_TRACK_COUNT"):
        monkeypatch.setattr(canvas, setting, getattr(canvas, setting))
    monkeypatch.setattr(canvas.GroupCanvasGame, "max_players", canvas.GroupCanvasGame.max_players)
    canvas.configure_experiment("live", target)
    assert canvas.GROUP_SIZE == canvas.GroupCanvasGame.max_players == target
    assert canvas.MIN_GROUP_SIZE == canvas.GroupCanvasGame.min_players == 1
    for size in range(1, target + 1):
        game = driving_game(condition="live", humans=size, count=0)
        assert len(game.outcome()["participant_ids"]) == size
        assert len(game.view(0)["players"]) == size


def test_three_humans_share_a_round_and_resume_with_bots(monkeypatch):
    monkeypatch.setattr(canvas.GroupCanvasGame, "min_players", 3)
    monkeypatch.setattr(canvas.GroupCanvasGame, "max_players", 4)
    game = driving_game(condition="live", humans=3)
    assert len(game.outcome()["participant_ids"]) == 3
    before = game.view(0)["players"]
    assert set(before) == {"0", "1", "2", "driver:1", "driver:2"}
    assert all(game.view(seat)["players"] == before for seat in range(3))
    game.leave(2, now=1)
    game.join(2, now=2)
    assert game.view(2)["players"] == before


@pytest.mark.parametrize(
    "count,algorithm",
    [(True, "collective"), (-1, "collective"), (9, "collective"), (0, "none")],
)
def test_driving_bot_settings_are_validated(count, algorithm):
    with pytest.raises(ValueError, match="BOT_"):
        driving_game(count=count, algorithm=algorithm)


def test_driving_bots_follow_only_issued_guidance_and_resume(monkeypatch):
    start = 1_000_000
    monkeypatch.setattr(
        canvas.policy_advice,
        "warning_goals",
        lambda _: (
            (start + 300_000, start + 900_000, None, (35.25, -97.0), "Tornado Warning"),
            (start + 300_000, start + 900_000, None, (35.6, -96.8), "Tornado Warning"),
        ),
    )
    individual = driving_game(algorithm="individualistic", start=False)
    collective = driving_game(algorithm="collective")

    def bot_state(game):
        return game.state["driving_bots"]

    def positions():
        return [(p["x"], p["y"]) for p in bot_state(individual)["poses"]]

    original = positions()
    individual.tick(1)
    assert positions() == original
    assert bot_state(individual)["dispatch"]["bucket"] == -1
    individual.start()
    individual.tick(0)
    individual.tick(4)
    assert positions() == original
    assert bot_state(individual)["dispatch"]["targets"] == [None, None]
    individual.tick(4.2)
    collective.tick(4.2)
    assert positions() == original
    assert (
        bot_state(individual)["dispatch"]["targets"]
        != bot_state(collective)["dispatch"]["targets"]
    )
    individual.tick(4.3)
    assert (
        0
        < max(np.linalg.norm(np.subtract(a, b)) for a, b in zip(original, positions()))
        <= 2.001
    )
    before = individual.view(0)["players"]
    individual.leave(0, now=4.4)
    individual.join(0, now=4.5)
    assert individual.view(0)["players"] == before
    individual.tick(4.6)
    assert individual.view(0)["players"] != before


def test_driving_bots_and_human_collect_independently(monkeypatch):
    monkeypatch.setattr(canvas.policy_advice, "warning_goals", lambda _: ())
    # The long collection line crosses every deterministic spawn.
    target = {
        "id": "test-target",
        "x": 20,
        "y": 320,
        "line": [[20, 320], [620, 320]],
        "radius": 4,
        "start_ms": 1000,
        "end_ms": 2000,
    }
    game = driving_game(condition="live", targets=[target])
    game.tick(GO - 0.1)
    assert game.state["driving_bots"]["dispatch"]["bucket"] == -1
    game.tick(GO + 0.9)
    assert all(
        not driver["score"]
        for driver in game.outcome()["driving_bots"]["drivers"].values()
    )
    game.tick(GO + 1)
    assert game.view(0)["collected_coin_ids"] == []
    assert game.view(0)["bonus"] == 0
    game.send(0, collect(y=321), now=GO + 1.5)
    game.tick(GO + 1.75)
    game.tick(GO + 2.1)
    outcome = game.outcome()
    assert [
        driver["score"] for driver in outcome["driving_bots"]["drivers"].values()
    ] == [1, 1]
    assert game.answer(0)["collected_coin_ids"] == ["test-target"]
    assert game.game.performance_reward(outcome, FINISHED, 0) == 0.1
    assert "driving_bots" not in game.answer(0)


def test_bot_movement_cannot_tunnel_through_a_lake(monkeypatch):
    monkeypatch.setattr(canvas.policy_advice, "warning_goals", lambda _: ())
    lake = {"points": [[400, 40], [410, 40], [410, 600], [400, 600]]}
    game = driving_game(count=1, obstacles=[lake])
    game.tick(0)
    bots = game.state["driving_bots"]
    pose = bots["poses"][0]
    assert pose["x"] < 400
    bots["dispatch"]["targets"] = [{"x": 550, "y": 320}]
    game.tick(12)
    assert game.view(0)["players"][pose["participant_id"]]["x"] < 400


@pytest.mark.parametrize(
    ("mode", "settings"),
    [
        ("none", {"advice_mode": "none", "show_algorithmic_advice": True}),
        ("collective", {"advice_mode": "collective"}),
        ("individualistic", {"advice_mode": "individualistic"}),
        ("collective", {"show_algorithmic_advice": True}),
    ],
)
def test_advice_is_causal_private_and_updated_on_the_archive_clock(
    monkeypatch, mode, settings
):
    start = 1_000_000
    projection = {
        "lat_min": 34.0,
        "lat_max": 36.0,
        "lng_min": -98.0,
        "lng_max": -96.0,
        "scale": 100.0,
    }
    calls = []

    def warning_goals(label):
        calls.append(label)
        return (
            (start + 300_000, start + 600_000, None, (35.0, -96.8), "Tornado Warning"),
            (start + 300_000, start + 600_000, None, (35.0, -97.3), "Tornado Warning"),
        )

    monkeypatch.setattr(canvas.policy_advice, "warning_goals", warning_goals)
    game = LocalGame(
        canvas.GroupCanvasGame,
        players=2,
        settings={
            "condition": "live",
            **settings,
            "world": {
                "seed": 51,
                "world_id": "test-world",
                "session_label": "test-session",
                "canvas_size": 640,
                "projection": projection,
                "trial_seconds": 300,
                "raw_time_min_ms": start,
                "raw_time_max_ms": start + 6 * 3_600_000,
                "spawn_points": [{"x": 320, "y": 320}],
                "reward_targets": [],
            },
        },
    )
    game.tick(GO - 0.1)
    assert not calls
    game.tick(GO)
    if mode == "none":
        game.tick(GO + 4.2)
        assert not calls
        assert "advice_target" not in game.view(0)
        assert "algorithmic_advice" not in game.outcome()
        assert game.outcome()["advice_mode"] == game.answer(0)["advice_mode"] == "none"
        return
    assert game.view(0)["advice_target"] is None
    game.tick(GO + 4)
    assert len(calls) == 1
    game.tick(GO + 4.2)  # Just over five minutes in the compressed weather timeline.
    views = [game.view(i) for i in range(2)]
    assert all(set(view["advice_target"]) == {"x", "y"} for view in views)
    assert (views[0]["advice_target"] == views[1]["advice_target"]) == (
        mode == "individualistic"
    )
    assert all("advice" not in view for view in views)
    assert game.outcome()["advice_mode"] == game.answer(0)["advice_mode"] == mode
    assert game.outcome()["algorithmic_advice"] == {
        "model": "reachable_interval_v1",
        "lambda_fit": 0.0,
        "rho": 0.25,
        "alpha": 1.0 if mode == "individualistic" else 0.0,
    }
    game.tick(GO + 8.4)
    assert game.view(0)["advice_target"] is None


def test_forecast_can_guide_far_car_but_not_before_issue_or_after_an_empty_issue(
    monkeypatch,
):
    advice_module = canvas.policy_advice
    start = 1_000_000
    minute = 60_000
    end = start + 180 * minute
    frame = advice_module.ArrivalFrame(
        np.array([[35.0, -95.0]]), np.array([0.0, 150.0]), np.array([[0.8, 0.8]])
    )
    monkeypatch.setitem(advice_module.MODEL["sessions"], "forecast-test", [start, end])
    monkeypatch.setattr(
        advice_module,
        "_forecast_table",
        lambda label: ([start + 15 * minute, start + 30 * minute], (frame, None)),
    )
    monkeypatch.setattr(advice_module, "warning_goals", lambda label: ())
    advice = {
        "raw_start_ms": start,
        "raw_end_ms": end,
        "duration": 180,
        "bucket": -1,
        "canvas_size": 640,
        "projection": {
            "lat_min": 34.0,
            "lat_max": 36.0,
            "lng_min": -98.0,
            "lng_max": -96.0,
            "scale": 100.0,
        },
    }
    poses = [{"x": 320, "y": 320}]
    advice_module.update_advice(advice, poses, "forecast-test", 14)
    assert advice["targets"] == [None]
    advice_module.update_advice(advice, poses, "forecast-test", 15)
    assert advice["targets"][0]["x"] > 320
    advice_module.update_advice(advice, poses, "forecast-test", 30)
    assert advice["targets"] == [None]


def test_scored_nodes_use_only_canonical_weather_sessions():
    nodes = canvas.get_world_nodes()
    labels = {node.definition["session_label"] for node in nodes}
    assert len(labels) == len(nodes) == 8
    assert {"01_2026-06-22T00_00_00Z", "02_2026-06-12T00_00_00Z"} <= labels
    assert labels.isdisjoint({"05_2026-06-11T22_15_00Z", "06_2026-06-21T22_15_00Z"})
    windows = sorted(
        (node.definition["raw_time_min_ms"], node.definition["raw_time_max_ms"])
        for node in nodes
    )
    assert all(end <= start for (_, end), (start, _) in zip(windows, windows[1:]))


def test_scored_catalog_rejects_shared_source_reports(tmp_path, monkeypatch):
    worlds = importlib.import_module(f"{ROOT.name}.session_worlds")
    monkeypatch.setattr(worlds, "SCORED_SESSION_LABELS", {"session-a", "session-b"})
    for label in sorted(worlds.SCORED_SESSION_LABELS):
        folder = tmp_path / "streamlined_sessions" / label
        folder.mkdir(parents=True)
        (folder / "tornadoes.csv").write_text("report_id\nshared-report\n")

    with pytest.raises(RuntimeError, match="shared-report.*session-a.*session-b"):
        worlds.load_world_definitions(
            static_root=tmp_path,
            canvas_size=640,
            trial_seconds=180,
            coin_radius=10,
            coin_bonus=0.1,
            include_browser_layers=False,
        )


def test_every_bundled_round_has_causal_server_forecast_tables():
    advice = canvas.policy_advice
    worlds = importlib.import_module(f"{ROOT.name}.session_worlds")
    folders = worlds.discover_session_dirs(ROOT / "static")
    assert {folder.name for folder in folders} == advice.MODEL["sessions"].keys()
    for folder in folders:
        start, end = worlds._time_window(
            worlds._load_storms(folder / "storms.csv"),
            worlds._load_warnings(folder / "warnings.csv"),
            worlds._load_tornadoes(folder / "tornadoes.csv"),
        )
        assert [start, end] == advice.MODEL["sessions"][folder.name]
        issues, frames = advice._forecast_table(folder.name)
        assert issues[0] == start
        assert len(issues) == len(frames)
        assert np.all(np.diff(issues) == advice.MODEL["issue_minutes"] * 60_000)
        assert issues[-1] < end
        assert any(frame is not None for frame in frames)
        for issue, frame in zip(issues, frames, strict=True):
            if frame is not None:
                assert frame.risk.shape == (len(frame.points), len(frame.leads))
                assert 0 < frame.leads[-1] <= min(360, (end - issue) / 60_000) + 1e-8


def test_real_bundled_world_produces_a_live_target():
    worlds = importlib.import_module(f"{ROOT.name}.session_worlds")
    folder = worlds.discover_session_dirs(ROOT / "static")[0]
    world = worlds.build_world_from_session_dir(
        folder,
        canvas_size=640,
        trial_seconds=300,
        coin_radius=10,
        coin_bonus=0.1,
        include_browser_layers=False,
    )
    game = LocalGame(
        canvas.CanvasGame,
        players=1,
        settings={
            "condition": "social",
            "advice_mode": "collective",
            "world": world,
        },
    )
    for now in range(world["trial_seconds"]):
        game.tick(now)
        if target := game.view(0)["advice_target"]:
            assert set(target) == {"x", "y"}
            assert all(np.isfinite(value) for value in target.values())
            break
    else:
        pytest.fail("No steering target during the bundled round")
