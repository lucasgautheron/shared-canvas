"""Airdrop trials and their server-owned Live Games state.

The browser computes human driving physics. The runner drives bots, owns
round time and scoring, and stores poses for resume.
"""

from __future__ import annotations

import math
import random
from itertools import pairwise
from pathlib import Path

from dominate import tags
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from psynet.asset import asset
from psynet.live_game import (
    FINISHED,
    LiveGame,
    LiveGamePage,
    LiveMessage,
    PlayLiveGame,
    Reject,
)
from psynet.modular_page import Control, ModularPage
from psynet.page import InfoPage
from psynet.timeline import Event, join
from psynet.trial.static import StaticNode, StaticTrial
from pydantic import Field

from . import driving_bots, policy_advice
from .session_worlds import (
    PLAYER_RADIUS,
    PLAYER_SPEED_LIMIT_MPH,
    load_world_definitions,
    node_definition_from_world,
    write_world_json,
)

GROUP_TYPE = "game_group"
GROUPER_ID = f"{GROUP_TYPE}_grouper"
LIVE_GROUP_SIZE = 2
GROUP_SIZE = 1
MIN_GROUP_SIZE = 1
CANVAS_SIZE = 640
CANVAS_RENDER_WIDTH = 960
CANVAS_RENDER_HEIGHT = 540
TRIAL_SECONDS = 3 * 60
LIVE_COUNTDOWN_SECONDS = 5
LIVE_START_BUFFER_SECONDS = 2
SESSION_TRIALS_PER_PARTICIPANT = 4
SEND_INTERVAL_MS = 100
DRAW_INTERVAL_MS = 25
COIN_RADIUS = 10
COIN_BONUS = 0.10
BONUS_COOLDOWN_SECONDS = 5
DEFAULT_REPLAY_TRACK_COUNT = 16
REPLAY_TRACK_COUNT = 0
CHASER_TRACK_VISIBLE_MS = 30 * 60 * 1000
LOBBY_PAGE_LABEL = "canvas_lobby"
LOBBY_CANVAS_SIZE = 10
LOBBY_PLAYER_RADIUS = 0.5
LOBBY_MAX_PLAYER_SPEED = 1.5
ROUND_START_MESSAGE = (
    "You will now be playing the game. "
    f"Your car speed will be limited to {PLAYER_SPEED_LIMIT_MPH} mph."
)
TUTORIAL_PAGE_LABEL = "guided_driving_tutorial"
TUTORIAL_MAX_PLAYER_SPEED = 1.5
TUTORIAL_MOVEMENT_THRESHOLD = 1.5
COLLECTION_TIME_GRACE_MS = 750
PLAYER_COLORS = ["#1f77b4", "#d62728", "#2ca02c", "#9467bd", "#ff7f0e", "#17becf"]
EXPERIMENT_CONDITIONS = {"asocial", "social", "live"}
EXPERIMENT_CONDITION = None

_ROOT = Path(__file__).resolve().parent
_TEMPLATES = Environment(
    loader=FileSystemLoader(_ROOT / "templates"), autoescape=select_autoescape()
)


def human_driver_counts(
    condition: str, human_count: int | None = None
) -> tuple[int, int]:
    """Resolve how many live seats and replay tracks the condition uses."""
    if condition not in EXPERIMENT_CONDITIONS:
        raise ValueError(f"Unknown experiment condition: {condition!r}")
    minimum, maximum = {
        "asocial": (1, 1),
        "social": (1, 1 + DEFAULT_REPLAY_TRACK_COUNT),
        "live": (LIVE_GROUP_SIZE, len(PLAYER_COLORS)),
    }[condition]
    if human_count is None:
        human_count = maximum if condition == "social" else minimum
    if type(human_count) is not int or not minimum <= human_count <= maximum:
        allowed = str(minimum) if minimum == maximum else f"{minimum} to {maximum}"
        raise ValueError(f"HUMAN_COUNT must be {allowed} (integer) in {condition} mode")
    return (1, human_count - 1) if condition == "social" else (human_count, 0)


def configure_experiment(condition: str, human_count: int | None = None) -> None:
    """Keep the matchmaking quorum and live-game player limits aligned."""
    group_size, replay_count = human_driver_counts(condition, human_count)
    global EXPERIMENT_CONDITION, GROUP_SIZE, REPLAY_TRACK_COUNT
    EXPERIMENT_CONDITION = condition
    GROUP_SIZE = group_size
    REPLAY_TRACK_COUNT = replay_count
    GroupCanvasGame.max_players = max(2, group_size)


def has_other_human_drivers():
    return GROUP_SIZE > 1 or REPLAY_TRACK_COUNT > 0


def get_world_nodes():
    worlds = load_world_definitions(
        static_root=_ROOT / "static",
        canvas_size=CANVAS_SIZE,
        trial_seconds=TRIAL_SECONDS,
        coin_radius=COIN_RADIUS,
        coin_bonus=COIN_BONUS,
        include_browser_layers=False,
    )
    if len({world["world_id"] for world in worlds}) < SESSION_TRIALS_PER_PARTICIPANT:
        raise RuntimeError("The study requires four distinct session worlds.")
    return [
        StaticNode(
            definition=node_definition_from_world(world),
            assets={"world": asset(write_world_json, extension=".json")},
        )
        for world in worlds
    ]


def _pose(key, index, x, y):
    return {
        "participant_id": str(key),  # renderer key; a seat number in scored rounds
        "label": f"Player {index + 1}",
        "color": PLAYER_COLORS[index % len(PLAYER_COLORS)],
        "x": x,
        "y": y,
        "vx": 0.0,
        "vy": 0.0,
        "heading": 0.0,
        "speed": 0.0,
        "revision": 0,
    }


def lobby_spawn_for_participant(participant_id):
    center = LOBBY_CANVAS_SIZE / 2
    radius = LOBBY_CANVAS_SIZE / 5
    # Spread arrivals without assigning the same slot to overlapping groups.
    angle = participant_id * math.pi * (3 - math.sqrt(5))
    x = round(center + radius * math.cos(angle), 2)
    y = round(center + radius * math.sin(angle), 2)
    pose = _pose(participant_id, participant_id, x, y)
    pose["heading"] = math.atan2(center - y, center - x)
    return pose


def _initial_poses(players, world, participant_ids):
    ordered_ids = sorted(participant_ids)
    seed = int(world["seed"]) + sum(p * 7919 for p in ordered_ids)
    rng = random.Random(seed)
    size = world["canvas_size"]
    margin = max(PLAYER_RADIUS + 8, 40)
    spots = [(float(p["x"]), float(p["y"])) for p in world.get("spawn_points", [])]
    spots = [(x, y) for x, y in spots if math.isfinite(x) and math.isfinite(y)]
    rng.shuffle(spots)
    spots_by_participant = {}
    for index, participant_id in enumerate(ordered_ids):
        if spots:
            x, y = spots[index % len(spots)]
            x, y = [min(size - margin, max(margin, p)) for p in (x, y)]
        else:
            x, y = [rng.uniform(margin, size - margin) for _ in range(2)]
        spots_by_participant[participant_id] = (index, round(x, 2), round(y, 2))
    return [
        _pose(seat, *spots_by_participant[participant_ids[seat]]) for seat in players
    ]


def _distance_to_target(target, x, y):
    distance = math.hypot(target["x"] - x, target["y"] - y)
    line = target.get("line") or []
    for (ax, ay), (bx, by) in pairwise(line):
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        t = (
            0
            if not length_sq
            else max(0, min(1, ((x - ax) * dx + (y - ay) * dy) / length_sq))
        )
        distance = min(distance, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return distance


def _award_collection(
    collections, target, x, y, game_time_ms, now_ms, *, bonus=COIN_BONUS
):
    coin_id = target["id"]
    entry = {
        "coin_id": coin_id,
        "public_coin_id": f"coin-{len(collections) + 1}",
        "x": round(x, 3),
        "y": round(y, 3),
        "bonus": bonus,
        "bonus_on_cooldown": bonus == 0,
        "game_time_ms": game_time_ms,
        "server_game_time_ms": now_ms,
        "target_start_ms": target["start_ms"],
        "target_end_ms": target["end_ms"],
    }
    collections[coin_id] = entry
    return entry


def _collection_bonus(state, player, now_ms):
    """Apply the payout cooldown to a valid human pickup on the scored clock."""
    bonuses = state.get("bonuses")
    if bonuses is None:
        # Checkpoints from before the cooldown paid every recorded pickup.
        bonuses = state["bonuses"] = [
            {
                "count": len(ledger),
                "last_paid_ms": max(
                    (entry["server_game_time_ms"] for entry in ledger.values()),
                    default=None,
                ),
            }
            for ledger in state["collections"]
        ]
    bonus = bonuses[player]
    last_paid = bonus["last_paid_ms"]
    if last_paid is not None and now_ms - last_paid < BONUS_COOLDOWN_SECONDS * 1000:
        return 0.0
    bonus["last_paid_ms"] = now_ms
    bonus["count"] += 1
    return COIN_BONUS


class Position(LiveMessage):
    """Report one browser-computed pose, including orientation for reloads."""

    type = "position"
    x: float = Field(ge=0, le=CANVAS_SIZE)
    y: float = Field(ge=0, le=CANVAS_SIZE)
    vx: float
    vy: float
    heading: float
    speed: float
    client_time: float = Field(ge=0)
    game_time_ms: float = Field(ge=0)

    def apply(self, game, state, player, now):
        if abs(now * 1000 - self.game_time_ms) > 2 * COLLECTION_TIME_GRACE_MS:
            raise Reject("stale_position")
        pose = state["players"][player]
        pose.update(self.model_dump())
        pose["revision"] += 1


class Collect(LiveMessage):
    """Attempt to collect a target at the given pose and estimated round time."""

    type = "collect"
    coin_id: str = Field(min_length=1, max_length=128)
    x: float = Field(ge=0, le=CANVAS_SIZE)
    y: float = Field(ge=0, le=CANVAS_SIZE)
    client_time: float = Field(ge=0)
    game_time_ms: float = Field(ge=0)

    def apply(self, game, state, player, now):
        target = state["targets"].get(self.coin_id)
        if target is None:
            raise Reject("unknown_hidden_coin")
        # A browser estimate can absorb normal latency, but cannot move the
        # receipt or the claim outside the target's grace window.
        now_ms = now * 1000
        earliest = target["start_ms"] - COLLECTION_TIME_GRACE_MS
        latest = target["end_ms"] + COLLECTION_TIME_GRACE_MS
        if (
            abs(now_ms - self.game_time_ms) > COLLECTION_TIME_GRACE_MS
            or not earliest <= now_ms <= latest
            or not earliest <= self.game_time_ms <= latest
        ):
            raise Reject("not_available")
        if _distance_to_target(target, self.x, self.y) > target.get(
            "radius", COIN_RADIUS
        ):
            raise Reject("too_far")
        collections = state["collections"][player]
        if self.coin_id in collections:
            raise Reject("already_awarded")
        entry = _award_collection(
            collections,
            target,
            self.x,
            self.y,
            self.game_time_ms,
            now_ms,
            bonus=_collection_bonus(state, player, now_ms),
        )
        game.record("airdrop_collected", {"player": player, **entry})


class CanvasGame(LiveGame):
    """Relay poses and score airdrops on the Dallinger round clock."""

    name = "airdrop_canvas"
    min_players = max_players = 1
    messages = (Position, Collect)
    countdown_seconds = 0
    start_delay_seconds = 0
    duration = TRIAL_SECONDS
    ready_timeout = 90
    away_timeout = 45
    tick_rate = 1000 / SEND_INTERVAL_MS
    send_views_on_messages = False

    def initial_state(self, players, settings):
        world = settings["world"]
        advice_mode = policy_advice.configured_mode(settings)
        bot_count, bot_algorithm = driving_bots.validate_settings(
            settings.get("bot_count", 0),
            settings.get("bot_algorithm", driving_bots.DEFAULT_ALGORITHM),
            condition=settings["condition"],
        )
        state = {
            "players": _initial_poses(
                players, world, settings.get("participant_ids", players)
            ),
            "targets": {target["id"]: target for target in world["reward_targets"]},
            "collections": [{} for _ in players],
            "bonuses": [{"count": 0, "last_paid_ms": None} for _ in players],
            "world_id": world["world_id"],
            "session_label": world["session_label"],
            "experiment_condition": settings["condition"],
            "advice_mode": advice_mode,
        }
        if advice_mode != "none":
            state["advice"] = policy_advice.initial_advice(
                world, advice_mode, len(players)
            )
        if bot_count:
            state["driving_bots"] = driving_bots.initial_state(
                bot_count, bot_algorithm, world, state["players"], PLAYER_COLORS
            )
        return state

    def tick(self, state, now):
        now -= self.start_delay_seconds
        if now < 0:
            return
        if (advice := state.get("advice")) is not None:
            policy_advice.update_advice(advice, state["players"], state["session_label"], now)
        if (bots := state.get("driving_bots")) is not None:
            if not bots["last_tick"] <= now < bots["dispatch"]["duration"]:
                return
            driving_bots.move(bots, state["session_label"], now)
            now_ms = now * 1000
            active = [
                target
                for target in state["targets"].values()
                if target["start_ms"] <= now_ms <= target["end_ms"]
            ]
            for pose, ledger in zip(bots["poses"], bots["collections"], strict=True):
                for target in active:
                    if target["id"] not in ledger and _distance_to_target(
                        target, pose["x"], pose["y"]
                    ) <= target.get("radius", COIN_RADIUS):
                        entry = _award_collection(
                            ledger, target, pose["x"], pose["y"], now_ms, now_ms
                        )
                        self.record(
                            "driver_airdrop_collected",
                            {
                                "driver_id": pose["participant_id"],
                                **entry,
                            },
                        )

    def view(self, state, player):
        visible = state["players"]
        if (bots := state.get("driving_bots")) is not None:
            visible = [*visible, *bots["poses"]]
        collections = state["collections"][player]
        bonuses = state.get("bonuses")
        paid_count = len(collections) if bonuses is None else bonuses[player]["count"]
        view = {
            "players": {
                pose["participant_id"]: {
                    key: pose[key]
                    for key in (
                        "participant_id",
                        "label",
                        "color",
                        "x",
                        "y",
                        "vx",
                        "vy",
                        "heading",
                        "speed",
                        "revision",
                    )
                }
                for pose in visible
            },
            "collected_coin_ids": list(collections),
            "bonus": round(COIN_BONUS * paid_count, 2),
            "world_id": state["world_id"],
        }
        if bots is not None:
            for pose in bots["poses"]:
                view["players"][pose["participant_id"]]["vehicle_model"] = "roof_camera"
        if (advice := state.get("advice")) is not None:
            view["advice_target"] = advice["targets"][player]
        return view

    def outcome(self, state, reason):
        outcome = {
            "world_id": state["world_id"],
            "session_label": state["session_label"],
            "experiment_condition": state["experiment_condition"],
            "advice_mode": state.get(
                "advice_mode", "collective" if "advice" in state else "none"
            ),
            "participant_ids": state["psynet"]["participant_ids"],
            "collections": [list(entries.values()) for entries in state["collections"]],
            "final_positions": [
                (
                    {key: pose[key] for key in ("x", "y", "vx", "vy")}
                    if pose["revision"]
                    else None
                )
                for pose in state["players"]
            ],
        }
        if (advice := state.get("advice")) is not None:
            outcome["algorithmic_advice"] = {
                "model": advice["model"], "lambda_fit": advice["lambda_fit"]
            }
            if "rho" in advice:
                outcome["algorithmic_advice"]["rho"] = advice["rho"]
            outcome["algorithmic_advice"]["alpha"] = advice.get("alpha", 0.0)
        if (bots := state.get("driving_bots")) is not None:
            outcome["driving_bots"] = {
                "count": len(bots["poses"]),
                "algorithm": bots["algorithm"],
                "drivers": {
                    pose["participant_id"]: {
                        "score": len(ledger),
                        "collections": list(ledger.values()),
                        "final_position": {
                            key: pose[key] for key in ("x", "y", "vx", "vy")
                        },
                    }
                    for pose, ledger in zip(
                        bots["poses"], bots["collections"], strict=True
                    )
                },
            }
        return outcome

    def answer(self, outcome, reason, player):
        entries = outcome["collections"][player]
        return {
            "completed_live_canvas": reason == FINISHED,
            "end_reason": reason,
            "participant_id": outcome["participant_ids"][player],
            "world_id": outcome["world_id"],
            "session_label": outcome["session_label"],
            "experiment_condition": outcome["experiment_condition"],
            "advice_mode": outcome.get(
                "advice_mode", "collective" if "algorithmic_advice" in outcome else "none"
            ),
            "collected_coin_ids": [entry["coin_id"] for entry in entries],
            "collected_public_coin_ids": [entry["public_coin_id"] for entry in entries],
            "collection_count": len(entries),
            "coin_bonus": self.performance_reward(outcome, reason, player),
            "final_position": outcome["final_positions"][player],
        }

    def performance_reward(self, outcome, reason, player):
        return round(sum(entry["bonus"] for entry in outcome["collections"][player]), 2)

    def bot(self, view, player, now):
        # Exercise the native recorded-input path in PsyNet's parallel bots.
        now -= self.start_delay_seconds
        if now < 0:
            return None
        pose = view["players"][str(player)]
        if pose["revision"] == 0:
            return Position(
                x=pose["x"],
                y=pose["y"],
                vx=0,
                vy=0,
                heading=0,
                speed=0,
                client_time=now * 1000,
                game_time_ms=now * 1000,
            )
        return None


class GroupCanvasGame(CanvasGame):
    name = "airdrop_canvas_pair"  # Keep the existing channel for multi-human rounds.
    min_players = MIN_GROUP_SIZE
    max_players = LIVE_GROUP_SIZE
    # PsyNet starts its shared clock when all pages connect and sync their clocks.
    # Leave time for the first 3D frame before displaying the countdown.
    countdown_seconds = LIVE_COUNTDOWN_SECONDS
    start_delay_seconds = LIVE_START_BUFFER_SECONDS + countdown_seconds
    duration = TRIAL_SECONDS + start_delay_seconds

    def apply(self, state, player, message, now, sent):
        if now < self.start_delay_seconds:
            raise Reject("countdown_in_progress")
        super().apply(state, player, message, now - self.start_delay_seconds, sent)


class GameAssets:
    """Assets shared by the tutorial, pre-match lobby and scored rounds."""

    @staticmethod
    def get_css_links():
        return ["/static/css/game.css"]

    @staticmethod
    def get_js_dependencies():
        return [
            "/static/js/three.min.js",
            "/static/js/game_tutorial.js",
            "/static/js/game_collision.js",
            "/static/js/game_3d.js",
        ]

    def get_js_page_modules(self):
        return ["/static/js/game_page.js"]

    def get_js_vars(self):
        return {"canvas_config": self.canvas_config}


class LobbyControl(GameAssets, Control):
    external_template = "game.html"
    macro = "game_control"

    def __init__(self, participant):
        self.participant = participant
        super().__init__(show_next_button=False)

    @property
    def canvas_config(self):
        pose = lobby_spawn_for_participant(int(self.participant.id))
        return {
            "mode": "lobby",
            "experiment_condition": EXPERIMENT_CONDITION,
            "role": pose["label"],
            "participant_id": pose["participant_id"],
            "canvas_size": LOBBY_CANVAS_SIZE,
            "canvas_width": CANVAS_RENDER_WIDTH,
            "canvas_height": CANVAS_RENDER_HEIGHT,
            "player_radius": LOBBY_PLAYER_RADIUS,
            "initial_player": pose,
            "max_player_speed": LOBBY_MAX_PLAYER_SPEED,
            "trial_seconds": 180,
        }

    def get_bot_response(self, experiment, bot, page, prompt):
        return None


def lobby_page(participant):
    return ModularPage(
        LOBBY_PAGE_LABEL,
        ROUND_START_MESSAGE if EXPERIMENT_CONDITION == "live" else "",
        LobbyControl(participant),
        save_answer=False,
        time_estimate=5,
        session_id=LOBBY_PAGE_LABEL,
        show_next_button=False,
    )


def session_start_page():
    return InfoPage(
        tags.div(
            tags.p(ROUND_START_MESSAGE),
            tags.p("Click Next when you are ready"),
        ),
        time_estimate=8,
        events={
            "submitEnable": Event(is_triggered_by="trialStart", delay=3.0, once=True)
        },
    )


class GameTrial(StaticTrial):
    time_estimate = TRIAL_SECONDS + 35
    sync_group_type = GROUP_TYPE
    live_game_class = CanvasGame

    def show_trial(self, experiment, participant):
        world = self.definition
        group = participant.active_sync_groups[GROUP_TYPE]
        participant_ids = sorted(
            (member.id for member in group.active_participants),
            key=group.seats.__getitem__,
        )
        advice_mode = policy_advice.configured_mode(experiment.var)
        bot_count, bot_algorithm = driving_bots.validate_settings(
            experiment.var.get("bot_count", 0),
            experiment.var.get("bot_algorithm", driving_bots.DEFAULT_ALGORITHM),
            condition=EXPERIMENT_CONDITION,
        )
        config = {
            "experiment_condition": EXPERIMENT_CONDITION,
            "show_other_drivers": (
                len(participant_ids) > 1 or REPLAY_TRACK_COUNT > 0 or bot_count > 0
            ),
            "show_algorithmic_advice": advice_mode != "none",
            "world_id": world["world_id"],
            "world_url": self.assets["world"].url,
            "canvas_size": world["canvas_size"],
            "canvas_width": CANVAS_RENDER_WIDTH,
            "canvas_height": CANVAS_RENDER_HEIGHT,
            "trial_seconds": TRIAL_SECONDS,
            "countdown_seconds": self.live_game_class.countdown_seconds,
            "start_delay_seconds": self.live_game_class.start_delay_seconds,
            "send_interval_ms": SEND_INTERVAL_MS,
            "draw_interval_ms": DRAW_INTERVAL_MS,
            "player_radius": PLAYER_RADIUS,
            "coin_radius": world["coin_radius"],
            "coin_bonus": COIN_BONUS,
            "max_player_speed": world["max_player_speed"],
            "speed_limit_mph": world["speed_limit_mph"],
            "projection": world["projection"],
            "storm_chaser_track_count": REPLAY_TRACK_COUNT,
            "chaser_track_visible_ms": CHASER_TRACK_VISIBLE_MS,
            "timing": {
                key: world[key]
                for key in (
                    "game_start_ms",
                    "game_end_ms",
                    "raw_time_min_ms",
                    "raw_time_max_ms",
                )
            },
        }
        html = Markup(
            _TEMPLATES.get_template("game.html").module.game_control(
                {"canvas_config": config}
            )
        )
        play = PlayLiveGame(
            group_type=GROUP_TYPE,
            game_class=self.live_game_class,
            settings={
                "world": world,
                "condition": EXPERIMENT_CONDITION,
                "participant_ids": participant_ids,
                "advice_mode": advice_mode,
                "bot_count": bot_count,
                "bot_algorithm": bot_algorithm,
            },
            page=LiveGamePage(
                "game",
                html,
                module="/static/js/game_page.js",
                css_links=GameAssets.get_css_links(),
                js_dependencies=GameAssets.get_js_dependencies(),
                page_config={"canvas_config": config},
                time_estimate=self.live_game_class.duration + 5,
                waiting_status=None,
            ),
            max_wait_time=90,
            absent_action="fail",
        )
        return play if EXPERIMENT_CONDITION == "live" else join(session_start_page(), play)

    def format_answer(self, raw_answer, **kwargs):
        if isinstance(raw_answer, dict):
            return raw_answer
        return {
            "completed_live_canvas": False,
            "end_reason": "no_result",
            "experiment_condition": EXPERIMENT_CONDITION,
            "world_id": self.definition["world_id"],
            "participant_id": self.participant_id,
            "coin_bonus": 0.0,
            "collection_count": 0,
            "collected_coin_ids": [],
            "collected_public_coin_ids": [],
            "final_position": None,
            "session_label": self.definition["session_label"],
        }

    def score_answer(self, answer, definition):
        return (answer or {}).get("collection_count", 0)

    def show_feedback(self, experiment, participant):
        answer = self.answer or {}
        return InfoPage(
            tags.div(
                tags.h2(
                    "Navigation complete"
                    if answer.get("completed_live_canvas")
                    else "Navigation ended"
                ),
                tags.p(f"Your airdrop bonus is ${answer.get('coin_bonus', 0):.2f}."),
                tags.p("Thank you for completing the airdrop search."),
            ),
            time_estimate=5,
        )


class GroupGameTrial(GameTrial):
    live_game_class = GroupCanvasGame
