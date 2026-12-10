"""NumPy-only dispatch shared by replay and the PsyNet experiment."""

from dataclasses import dataclass

import numpy as np

TARGETS_PER_SOURCE = 6
ARRIVAL_HALF_LIFE_MINUTES = 120


@dataclass(frozen=True)
class ArrivalFrame:
    points: np.ndarray
    leads: np.ndarray
    risk: np.ndarray

    def at_arrival(self, travel_minutes, age_minutes):
        arrival = travel_minutes + age_minutes
        upper = np.searchsorted(self.leads, arrival, side="right").clip(
            1, len(self.leads) - 1
        )
        lower = upper - 1
        fraction = (
            (arrival - self.leads[lower]) / (self.leads[upper] - self.leads[lower])
        ).clip(0, 1)
        columns = np.arange(len(self.points))
        value = (1 - fraction) * self.risk[columns, lower] + fraction * self.risk[
            columns, upper
        ]
        return np.where(arrival <= self.leads[-1] + 1e-9, value, 0)


def _relative(positions, goals):
    """Local east/north displacements from great-circle distance and bearing."""
    origin = np.radians(positions)[:, None, :]
    dest = np.radians(goals)[None, :, :]
    lat, lon = origin[..., 0], origin[..., 1]
    target_lat = dest[..., 0]
    dlon = dest[..., 1] - lon
    a = (
        np.sin((target_lat - lat) / 2) ** 2
        + np.cos(lat) * np.cos(target_lat) * np.sin(dlon / 2) ** 2
    )
    distance = 2 * 6371.0 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
    bearing = np.arctan2(
        np.sin(dlon) * np.cos(target_lat),
        np.cos(lat) * np.sin(target_lat)
        - np.sin(lat) * np.cos(target_lat) * np.cos(dlon),
    )
    return np.stack((distance * np.sin(bearing), distance * np.cos(bearing)), axis=-1)


def _joint_choices(prob, weights, cost, strength, *, alpha=0.0):
    """Two deterministic coordinate sweeps, starting from the first candidate."""
    if alpha == 1:
        # With additive coverage there is no interaction between candidate choices.
        score = strength * (prob @ weights) - cost
        best = score.argmax(axis=1)
        return np.where(
            score[np.arange(len(prob)), best] > score[:, 0] + 1e-12, best, 0
        )
    team = np.zeros(len(prob), dtype=int)
    missed = 1 - prob[:, 0]
    for order in (range(len(prob)), range(len(prob) - 1, -1, -1)):
        for i in order:
            others = missed.prod(axis=0) / missed[i]
            if alpha:
                others = alpha + (1 - alpha) * others
            objective = strength * (prob[i] @ (weights * others)) - cost[i]
            best = int(objective.argmax())
            if objective[best] > objective[team[i]] + 1e-12:
                team[i] = best
                missed[i] = 1 - prob[i, best]
    return team


def _timeline(frame, age):
    """Approximate one possible event time per hotspot using its warning curve."""
    end = frame.leads[1:]
    valid = end > age
    if not valid.any():
        return None
    end = end[valid]
    original_start = frame.leads[:-1][valid]
    start = np.maximum(age, original_start)
    left = frame.risk[:, :-1][:, valid]
    right = frame.risk[:, 1:][:, valid]
    left = left + (right - left) * ((start - original_start) / (end - original_start))
    width = end - start
    mass = 0.5 * (left + right) * width
    peak = np.maximum(left, right).max(axis=1)
    total = mass.sum(axis=1)
    mass *= np.divide(peak, total, out=np.zeros_like(total), where=total > 0)[:, None]
    return end - age, width, mass.T


def _forecast_signal(positions, frame, age, speed, mode):
    if frame is None:
        return None, None
    relative = _relative(positions, frame.points)
    eta = np.linalg.norm(relative, axis=-1) / speed
    timeline = None
    if mode == "reachable_interval":
        timeline = _timeline(frame, age)
        if timeline is None:
            return None, None
        end, width, weights = timeline
        reachable = ((end - eta[..., None]) / width).clip(0, 1)
        mass = np.sum(reachable * weights.T, axis=-1)
    else:
        mass = frame.at_arrival(eta, age)
        if mode == "discounted_eta":
            mass *= np.exp2(-eta / ARRIVAL_HALF_LIFE_MINUTES)
    return ((frame.points, relative, mass), timeline) if mass.any() else (None, None)


def _current_signal(positions, warnings, speed, staging, sigma, severe_weight):
    if not warnings:
        return None
    points = np.asarray([point for point, _ in warnings])
    risk = np.asarray([1.0 if tornado else severe_weight for _, tornado in warnings])
    relative = _relative(positions, points)
    distance = np.linalg.norm(relative, axis=-1)
    gap = np.maximum(0, distance - staging * speed)
    mass = risk * np.exp(-0.5 * (gap / sigma) ** 2) * (gap <= 3 * sigma)
    return (points, relative, mass) if mass.any() else None


def dispatch(
    positions,
    warnings,
    forecast,
    age,
    *,
    rho,
    speed,
    staging,
    sigma,
    severe_weight,
    mode="reachable_interval",
    alpha=0.0,
):
    """Return one destination or stay per live seat, using only observed inputs."""
    k = len(positions)
    if not k:
        return ()
    future, timeline = (
        _forecast_signal(positions, forecast, age, speed, mode) if rho else (None, None)
    )
    current = (
        _current_signal(positions, warnings, speed, staging, sigma, severe_weight)
        if rho < 1 or future is None
        else None
    )
    if current is None and future is None:
        return (None,) * k
    if current is None:
        sources = ((1.0, future),)
    elif future is None:
        sources = ((1.0, current),)
    else:
        sources = ((1 - rho, current), (rho, future))

    points = np.concatenate([source[0] for _, source in sources])
    relative = np.concatenate([source[1] for _, source in sources], axis=1)
    masses = np.concatenate([source[2] for _, source in sources], axis=1)
    weights = np.concatenate(
        [np.full(len(source[0]), weight) for weight, source in sources]
    )
    candidates, offset = [np.full((k, 1), -1)], 0
    for _, source in sources:
        mass = source[2]
        ranked = np.argsort(-mass, axis=1, kind="stable")[:, :TARGETS_PER_SOURCE]
        valid = np.take_along_axis(mass, ranked, axis=1) > 0
        candidates.append(np.where(valid, ranked + offset, -1))
        offset += mass.shape[1]
    indices = np.concatenate(candidates, axis=1)
    destinations = np.where(
        (indices >= 0)[..., None],
        relative[np.arange(k)[:, None], np.maximum(indices, 0)],
        0.0,
    )

    def kernel(residual):
        return 0.95 * np.exp(-0.5 * np.sum(residual**2, axis=-1) / sigma**2)

    if timeline is None:
        probability = kernel(relative[:, None] - destinations[:, :, None])
        probability *= masses[:, None]
    else:
        end, width, time_mass = timeline
        n = len(future[0])
        probability = kernel(relative[:, None, :-n] - destinations[:, :, None])
        probability *= masses[:, None, :-n]
        travel = np.linalg.norm(destinations, axis=-1) / speed
        midpoint = end - 0.5 * width
        fraction = (midpoint / np.maximum(travel[..., None], 1e-12)).clip(0, 1)
        position = fraction[..., None] * destinations[:, :, None]
        time_index, point_index = np.nonzero(time_mass)
        delta = future[1][:, None, point_index] - position[:, :, time_index]
        probability = np.concatenate((probability, kernel(delta)), axis=-1)
        weights = np.r_[weights[:-n], weights[-n] * time_mass[time_index, point_index]]

    choice = _joint_choices(
        probability, weights, np.zeros(indices.shape), 1.0, alpha=alpha
    )
    selected = indices[np.arange(k), choice]
    return tuple(None if j < 0 else tuple(points[j]) for j in selected)
