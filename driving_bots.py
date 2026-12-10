"""Server-owned drivers, separate from PsyNet participants and test bots."""

import math
import random
from functools import lru_cache

from shapely.geometry import LineString, Point, Polygon
from shapely.strtree import STRtree

from . import policy_advice
from .session_worlds import PLAYER_RADIUS

MAX_BOT_COUNT = 8
DEFAULT_ALGORITHM = "individualistic"


def validate_settings(count, algorithm, *, condition):
    if type(count) is not int or not 0 <= count <= MAX_BOT_COUNT:
        raise ValueError(f"BOT_COUNT must be an integer from 0 to {MAX_BOT_COUNT}")
    assert condition != "asocial" or count == 0, "BOT_COUNT must be 0 in asocial mode"
    if algorithm not in tuple(policy_advice.ADVICE_ALPHA):
        raise ValueError("BOT_ALGORITHM must be 'collective' or 'individualistic'")
    return count, algorithm


@lru_cache(maxsize=32)
def _lake_index(rings):
    return STRtree([Polygon(ring) for ring in rings])


def _clear(lakes, geometry):
    return lakes is None or not len(lakes.query(geometry, predicate="intersects"))


def initial_state(count, algorithm, world, humans, colors):
    """Choose deterministic land spawns without changing the human spawn draw."""
    rng = random.Random(f"{world['seed']}:driving-bots")
    margin = max(PLAYER_RADIUS, 8)
    limit = world["canvas_size"] - margin
    obstacles = [lake["points"] for lake in world.get("lake_obstacles", [])]
    state = {
        "algorithm": algorithm,
        "dispatch": policy_advice.initial_advice(world, algorithm, count),
        "poses": [],
        "collections": [{} for _ in range(count)],
        "obstacles": obstacles,
        "last_tick": 0.0,
        "margin": margin,
        "limit": limit,
        "max_speed": world["max_player_speed"],
    }
    lakes = _lakes(state)
    occupied = [(pose["x"], pose["y"]) for pose in humans]
    candidates = [(spot["x"], spot["y"]) for spot in world.get("spawn_points", [])]
    rng.shuffle(candidates)
    candidates.extend(
        (rng.uniform(margin, limit), rng.uniform(margin, limit)) for _ in range(256)
    )
    for x, y in candidates:
        if not (margin <= x <= limit and margin <= y <= limit):
            continue
        if not _clear(lakes, Point(x, y)):
            continue
        if any(math.hypot(x - u, y - v) < 2 * margin for u, v in occupied):
            continue
        index = len(state["poses"])
        state["poses"].append(
            {
                "participant_id": f"driver:{index + 1}",
                "label": "Other driver",
                "color": colors[1 + (index + len(humans) - 1) % (len(colors) - 1)],
                "x": x,
                "y": y,
                "vx": 0.0,
                "vy": 0.0,
                "heading": 0.0,
                "speed": 0.0,
                "revision": 0,
            }
        )
        occupied.append((x, y))
        if len(occupied) == count + len(humans):
            return state
    raise ValueError(
        f"World {world['world_id']} has no clear spawn for all {count} driving bots"
    )


def _lakes(state):
    obstacles = state["obstacles"]
    return (
        _lake_index(tuple(tuple(map(tuple, ring)) for ring in obstacles))
        if obstacles
        else None
    )


def move(state, session_label, now):
    """Move using the previous dispatch, then refresh it at this tick's time.

    A late tick never moves a bot retroactively toward a newly issued forecast.
    """
    previous = state["last_tick"]
    if now < previous or now >= state["dispatch"]["duration"]:
        return
    dt = now - previous
    poses, dispatch = state["poses"], state["dispatch"]
    lakes = _lakes(state)
    for pose, target in zip(poses, dispatch["targets"], strict=True):
        if dt:
            _move_pose(pose, target, dt, state, lakes)
    state["last_tick"] = now
    policy_advice.update_advice(dispatch, poses, session_label, now)


def _move_pose(pose, target, dt, state, lakes):
    x, y = pose["x"], pose["y"]
    vx = vy = 0.0
    if target:
        margin, limit = state["margin"], state["limit"]

        def clamp(value):
            return min(limit, max(margin, value))

        dx, dy = clamp(target["x"]) - x, clamp(target["y"]) - y
        distance = math.hypot(dx, dy)
        if distance > 0:
            heading = math.atan2(dy, dx)
            step = min(distance, dt * state["max_speed"])
            # Try small turns if the direct segment would cross a shoreline.
            for offset in (0, math.pi / 6, -math.pi / 6, math.pi / 3, -math.pi / 3):
                u = clamp(x + step * math.cos(heading + offset))
                v = clamp(y + step * math.sin(heading + offset))
                if (u, v) != (x, y) and (
                    lakes is None or _clear(lakes, LineString(((x, y), (u, v))))
                ):
                    vx, vy = (u - x) / dt, (v - y) / dt
                    pose.update(x=u, y=v, heading=math.atan2(vy, vx))
                    break
    pose.update(vx=vx, vy=vy, speed=math.hypot(vx, vy), revision=pose["revision"] + 1)
