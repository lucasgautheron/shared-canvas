"""Inference-only port of tornado's joint_no_motion policy for live advice."""

import json
import math
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import numpy as np

from .session_worlds import (
    PLAYER_SPEED_LIMIT_MPH,
    _load_warnings,
    session_dir_for_label,
)

_ROOT = Path(__file__).resolve().parent
MODEL = json.loads((_ROOT / "models/joint_advice.json").read_text(encoding="utf-8"))
STEP_MS = MODEL["step_minutes"] * 60_000
EARTH_KM = 6371.0


def _centroid(rings):
    """Same local, area-weighted warning center as the offline dispatcher."""
    lat0, lon0 = rings[0][0]
    lat_sum = lon_sum = weight = 0.0
    for ring in rings:
        xy = [(lon - lon0, lat - lat0) for lat, lon in ring]
        area = x_sum = y_sum = 0.0
        for (x, y), (u, v) in pairwise([*xy, xy[0]]):
            cross = x * v - u * y
            area += cross
            x_sum += (x + u) * cross
            y_sum += (y + v) * cross
        if area:
            lat_sum += math.copysign(1, area) * y_sum / 3
            lon_sum += math.copysign(1, area) * x_sum / 3
            weight += abs(area)
    return (
        (lat0 + lat_sum / weight, lon0 + lon_sum / weight) if weight else (lat0, lon0)
    )


@lru_cache(maxsize=32)
def warning_goals(session_label):
    session_dir = session_dir_for_label(_ROOT / "static", session_label)
    return tuple(
        (
            w["seen_ms"],
            w["exp_ms"],
            w["event_key"],
            _centroid(w["polygons"]),
            w["event"],
        )
        for w in _load_warnings(session_dir / "warnings.csv")
        if w["event"] in {"Tornado Warning", "Severe Thunderstorm Warning"}
    )


def _offset(origin, target):
    lat, lon = map(math.radians, origin)
    lat2 = math.radians(target[0])
    dlon = math.radians(target[1] - origin[1])
    a = (
        math.sin((lat2 - lat) / 2) ** 2
        + math.cos(lat) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    distance = 2 * EARTH_KM * math.asin(math.sqrt(min(1, a)))
    bearing = math.atan2(
        math.sin(dlon) * math.cos(lat2),
        math.cos(lat) * math.sin(lat2)
        - math.sin(lat) * math.cos(lat2) * math.cos(dlon),
    )
    return distance * math.sin(bearing), distance * math.cos(bearing)


def _destination(origin, east, north):
    lat, lon = map(math.radians, origin)
    bearing = math.atan2(east, north)
    angular = math.hypot(east, north) / EARTH_KM
    lat2 = math.asin(
        math.sin(lat) * math.cos(angular)
        + math.cos(lat) * math.sin(angular) * math.cos(bearing)
    )
    lon2 = lon + math.atan2(
        math.sin(bearing) * math.sin(angular) * math.cos(lat),
        math.cos(angular) - math.sin(lat) * math.sin(lat2),
    )
    return math.degrees(lat2), (math.degrees(lon2) + 540) % 360 - 180


def _match(slots):
    """Exact rectangular matching for the experiment's one or two live seats."""
    if len(slots) == 1:
        return (int(slots[0].argmax()),)
    if len(slots) != 2:
        raise ValueError("Advice matching supports one or two live seats")
    first, second = slots
    best = int(second.argmax())
    available = np.arange(len(second)) != best
    runner_up = int(np.where(available, second, -np.inf).argmax())
    best_first = int(
        (first + np.where(available, second[best], second[runner_up])).argmax()
    )
    return best_first, best if best_first != best else runner_up


def _displacements(relative, weights):
    k = len(relative)
    budget = PLAYER_SPEED_LIMIT_MPH * 1.609344 * MODEL["staging_minutes"] / 60
    sigma = MODEL["coverage_km"]
    alpha = MODEL["alpha"]
    cost = MODEL["travel_cost"]
    distance2 = np.sum(relative**2, axis=-1)
    near = distance2.min(axis=0) <= (budget + 3 * sigma) ** 2
    if not near.any():
        return np.zeros((k, 2))
    relative, weights, distance2 = relative[:, near], weights[near], distance2[:, near]
    m = len(weights)

    def bounded(x):
        return x * (
            budget / np.maximum(budget, np.linalg.norm(x, axis=-1, keepdims=True))
        )

    reachable = np.maximum(0, np.sqrt(distance2) - budget)
    marginal = alpha + (1 - alpha) * 0.05 ** np.arange(k)
    values = np.exp(-0.5 * (reachable / sigma) ** 2) * weights - cost * np.minimum(
        1, distance2 / budget**2
    )
    slots = (values[:, :, None] * marginal).reshape(k, m * k)
    matching = np.zeros((k, 2))
    for i, col in enumerate(_match(np.concatenate((slots, np.zeros((k, k))), axis=1))):
        if col < m * k:
            matching[i] = relative[i, col // k]

    def objective(x):
        residual = relative[None, :, :, :] - x[:, :, None, :]
        p = 0.95 * np.exp(-0.5 * np.sum(residual**2, axis=-1) / sigma**2)
        missed = np.prod(1 - p, axis=1, keepdims=True)
        value = ((1 - alpha) * (1 - missed[:, 0]) + alpha * p.sum(axis=1)) @ weights
        value -= cost * np.sum(x**2, axis=(1, 2)) / budget**2
        marginal = ((1 - alpha) * missed / (1 - p) + alpha) * p * weights
        gradient = np.sum(marginal[:, :, :, None] * residual, axis=2) / sigma**2
        gradient -= 2 * cost * x / budget**2
        return value, gradient

    x = np.stack((np.zeros((k, 2)), bounded(matching)))
    values, gradient = objective(x)
    for step in (0.8, 0.6, 0.45, 0.32, 0.2, 0.1):
        norm = np.maximum(np.linalg.norm(gradient, axis=-1).max(axis=1), 1e-12)
        trial = bounded(x + gradient * (step * sigma / norm)[:, None, None])
        trial_values, trial_gradient = objective(trial)
        improve = trial_values > values
        x[improve], values[improve], gradient[improve] = (
            trial[improve],
            trial_values[improve],
            trial_gradient[improve],
        )
    return x[int(values.argmax())]


def _targets(positions, goals, raw_ms):
    latest = {}
    for i, (seen, end, key, center, event) in enumerate(goals):
        if seen <= raw_ms < end:
            key = key or (i,)
            if key not in latest or seen > latest[key][0]:
                latest[key] = (seen, center, event)
    if not latest or not positions:
        return [None for _ in positions]
    centers = [center for _, center, _ in latest.values()]
    weights = np.array(
        [
            1.0 if event == "Tornado Warning" else MODEL["severe_weight"]
            for _, _, event in latest.values()
        ]
    )
    relative = np.array(
        [[_offset(position, center) for center in centers] for position in positions]
    )
    moves = _displacements(relative, weights)
    return [
        _destination(position, east, north) if math.hypot(east, north) > 1e-6 else None
        for position, (east, north) in zip(positions, moves, strict=True)
    ]


def update_advice(advice, poses, session_label, now):
    """Advance the private advice state on the archive clock, not wall time."""
    span = advice["raw_end_ms"] - advice["raw_start_ms"]
    elapsed = span * min(1.0, now / advice["duration"])
    bucket = int(elapsed // STEP_MS)
    if bucket == advice["bucket"]:
        return
    p = advice["projection"]
    lat0 = (p["lat_min"] + p["lat_max"]) / 2
    lon0 = (p["lng_min"] + p["lng_max"]) / 2
    scale_x = p["scale"] * max(0.2, math.cos(math.radians(lat0)))
    scale_y = p["scale"]
    half = advice["canvas_size"] / 2
    positions = [
        (lat0 - (pose["y"] - half) / scale_y, lon0 + (pose["x"] - half) / scale_x)
        for pose in poses
    ]
    targets = _targets(
        positions, warning_goals(session_label), advice["raw_start_ms"] + elapsed
    )
    advice["targets"] = [
        (
            None
            if target is None
            else {
                "x": half + (target[1] - lon0) * scale_x,
                "y": half - (target[0] - lat0) * scale_y,
            }
        )
        for target in targets
    ]
    advice["bucket"] = bucket
