"""Private reachability advice from causal, precomputed warning forecasts."""

import json
import math
from bisect import bisect_right
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

import numpy as np

from .reachable_dispatch import ArrivalFrame, dispatch
from .session_worlds import (
    PLAYER_SPEED_LIMIT_MPH,
    _load_warnings,
    session_dir_for_label,
)

_ROOT = Path(__file__).resolve().parent
_BUNDLE = _ROOT / "models" / "reachable_advice_v1"
MODEL = json.loads((_BUNDLE / "model.json").read_text(encoding="utf-8"))
STEP_MS = MODEL["step_minutes"] * 60_000
ADVICE_ALPHA = {"collective": 0.0, "individualistic": 1.0}
ADVICE_MODES = ("none", *ADVICE_ALPHA)
_MISSING = object()


def validate_mode(mode):
    if mode not in ADVICE_MODES:
        raise ValueError(
            f"Unknown advice mode {mode!r}; expected {', '.join(ADVICE_MODES)}"
        )
    return mode


def configured_mode(settings):
    """Accept new settings and old saved rounds or PsyNet experiment configs."""
    mode = settings.get("advice_mode", _MISSING)
    if mode is _MISSING:
        mode = (
            "collective" if settings.get("show_algorithmic_advice", False) else "none"
        )
    return validate_mode(mode)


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


@lru_cache(maxsize=32)
def _forecast_table(session_label):
    with np.load(_BUNDLE / f"{session_label}.npz", allow_pickle=False) as data:
        issues, counts, points, leads, risk = (
            data[key] for key in ("issues", "counts", "points", "leads", "risk")
        )
    return issues, tuple(
        ArrivalFrame(points[i, :n], leads[i, :m], risk[i, :n, :m]) if n else None
        for i, (n, m) in enumerate(counts)
    )


def _forecast(session_label, raw_start_ms, raw_end_ms, raw_ms):
    if MODEL["sessions"].get(session_label) != [raw_start_ms, raw_end_ms]:
        return None, 0.0
    issues, frames = _forecast_table(session_label)
    i = bisect_right(issues, raw_ms) - 1
    if i < 0:
        return None, 0.0
    return frames[i], (raw_ms - int(issues[i])) / 60_000


def _targets(positions, goals, raw_ms, frame, age, *, alpha):
    latest = {}
    for i, (seen, end, key, center, event) in enumerate(goals):
        if seen <= raw_ms < end:
            key = key or (i,)
            if key not in latest or seen > latest[key][0]:
                latest[key] = (seen, center, event)
    return dispatch(
        positions,
        tuple(
            (center, event == "Tornado Warning") for _, center, event in latest.values()
        ),
        frame,
        age,
        rho=MODEL["rho"],
        speed=PLAYER_SPEED_LIMIT_MPH * 1.609344 / 60,
        staging=MODEL["staging_minutes"],
        sigma=MODEL["coverage_km"],
        severe_weight=MODEL["severe_weight"],
        alpha=alpha,
    )


def initial_advice(world, mode, count):
    """Build independent dispatcher state for a set of drivers."""
    return {
        "model": MODEL["version"],
        "lambda_fit": MODEL["lambda_fit"],
        "rho": MODEL["rho"],
        "alpha": ADVICE_ALPHA[mode],
        "projection": world["projection"],
        "raw_start_ms": world["raw_time_min_ms"],
        "raw_end_ms": world["raw_time_max_ms"],
        "duration": world["trial_seconds"],
        "canvas_size": world["canvas_size"],
        "bucket": -1,
        "targets": [None] * count,
    }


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
    start, end = advice["raw_start_ms"], advice["raw_end_ms"]
    raw_ms = start + bucket * STEP_MS
    frame, age = _forecast(session_label, start, end, raw_ms)
    targets = (
        _targets(
            positions,
            warning_goals(session_label),
            raw_ms,
            frame,
            age,
            alpha=advice.get("alpha", ADVICE_ALPHA["collective"]),
        )
        if raw_ms < end
        else (None,) * len(positions)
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
