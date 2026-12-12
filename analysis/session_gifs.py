"""Render scored Shared Canvas rounds from a PsyNet CSV export."""

import argparse
import csv
import json
import math
import sys
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from PIL import Image, ImageDraw, ImageFont

from session_worlds import (
    _load_spotter_tracks,
    build_world_from_session_dir,
    session_dir_for_label,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SIZE = 600
HEADER = 60
COLORS = (
    "#14202c",
    "#edf3f6",
    "#d9e3e9",
    "#9aaeb9",
    "#c5e1ef",
    "#f0f5fc",
    "#f6dda9",
    "#935711",
    "#f3bdc9",
    "#a63554",
    "#824700",
    "#6e37a8",
    "#ffffff",
    "#086ca1",
    "#018865",
    "#9b44c1",
    "#bd471a",
    "#3245ac",
    "#c42170",
)
(
    INK,
    MAP,
    GRID,
    BORDER,
    WATER,
    TEXT,
    POSSIBLE,
    POSSIBLE_EDGE,
    LIKELY,
    LIKELY_EDGE,
    SIGHTING,
    DROP,
    WHITE,
) = range(13)
PALETTE = bytes.fromhex("".join(color[1:] for color in COLORS)).ljust(768, b"\x00")
GAME_TYPES = {"airdrop_canvas", "airdrop_canvas_pair"}
TABLES = ("realtime_session", "realtime_event", "sync_group_round", "trial")


def decode(value):
    return json.loads(value) if value else {}


def rows(path, table):
    with (path / f"{table}.csv").open(newline="", encoding="utf-8-sig") as file:
        yield from csv.DictReader(file)


def database_dir(path):
    for candidate in (path, path / "database", path / "data"):
        if all((candidate / f"{table}.csv").is_file() for table in TABLES):
            return candidate
    raise ValueError(f"{path}: expected CSV tables {', '.join(TABLES)}")


def load_export(path):
    path = database_dir(path)
    sessions = {
        row["id"]: row
        for row in rows(path, "realtime_session")
        if row["game_type"] in GAME_TYPES
    }
    rounds = {
        row["id"]: row["live_game_id"]
        for row in rows(path, "sync_group_round")
        if row["live_game_id"] in sessions
    }
    definitions = {}
    for row in rows(path, "trial"):
        session_id = rounds.get(row["sync_group_round_id"])
        if session_id and session_id not in definitions and row["definition"]:
            definitions[session_id] = decode(row["definition"])
    events = defaultdict(list)
    for row in rows(path, "realtime_event"):
        if row["session_id"] in sessions and (
            row["event_type"] in {"checkpoint", "end"}
            or row["name"] == "psynet_game_started"
            or (row["event_type"] == "message" and row["status"] == "accepted")
        ):
            events[row["session_id"]].append(row)
    return sessions, definitions, events


def load_bot_positions(export, sessions):
    database = database_dir(export)
    positions = defaultdict(list)
    if (database / "bot_position.csv").is_file():
        for row in rows(database, "bot_position"):
            session = row["session_id"]
            if session in sessions:
                positions[session].append(
                    (
                        row["world_id"],
                        float(row["session_time"]),
                        float(row["started_at"]),
                        float(row["duration"]),
                        row["driver_id"],
                        float(row["x"]),
                        float(row["y"]),
                    )
                )
    return positions


@dataclass
class Track:
    times: list
    points: list
    max_gap_ms: int

    @classmethod
    def from_samples(cls, samples, max_gap_ms):
        samples = sorted(dict(samples).items())
        return cls([t for t, _ in samples], [xy for _, xy in samples], max_gap_ms)

    def at(self, time_ms):
        index = bisect_right(self.times, time_ms) - 1
        if index < 0:
            return None
        point = self.points[index]
        if index + 1 == len(self.times):
            return point
        gap = self.times[index + 1] - self.times[index]
        if gap > self.max_gap_ms:
            return point
        fraction = (time_ms - self.times[index]) / gap
        return tuple(
            a + (b - a) * fraction for a, b in zip(point, self.points[index + 1])
        )


def reconstruct(session, world, events, bot_positions=()):
    """Translate native event times to the scored clock (zero at Go)."""
    snapshots = []
    messages = defaultdict(list)
    started_at = None
    last_event = None
    for row in sorted(events, key=lambda row: int(row["id"])):
        time = float(row["session_time"]) if row["session_time"] else None
        if time is not None:
            last_event = max(time, last_event if last_event is not None else time)
        if row["name"] == "psynet_game_started":
            started_at = time
        elif row["event_type"] in {"checkpoint", "end"} and row["state"]:
            snapshots.append((time, decode(row["state"])))
        elif row["event_type"] == "message":
            payload = decode(row["payload"])
            if payload.get("type") == "position":
                messages[int(row["participant_id"])].append((time, payload["message"]))

    latest = decode(session.get("final_state") or session.get("checkpoint"))
    if latest:
        native = latest.get("psynet", {})
        latest_time = native.get("last_event")
        if latest_time is None:
            latest_time = last_event
        if latest_time is not None:
            last_event = max(
                latest_time, last_event if last_event is not None else latest_time
            )
        snapshots.append((latest_time, latest))
    state = snapshots[-1][1] if snapshots else {}
    psynet = state.get("psynet", {})
    outcome = decode(session.get("outcome"))
    ids = psynet.get("participant_ids") or outcome.get("participant_ids")
    if not ids:
        ids = decode(session.get("members")) or sorted(messages)
    started_at = (
        psynet.get("started_at") if psynet.get("started_at") is not None else started_at
    )
    duration = world["trial_seconds"]
    lead_in = max(0, (psynet.get("duration") or duration) - duration)
    go_at = None if started_at is None else started_at + lead_in

    def game_time(time, pose=None):
        if time is not None and go_at is not None:
            return (time - go_at) * 1000
        return pose.get("game_time_ms") if pose is not None else 0

    tracks = {}
    for seat, participant in enumerate(ids):
        samples = []
        recorded = messages[int(participant)]
        for time, snapshot in snapshots:
            players = snapshot.get("players", [])
            if seat < len(players):
                pose = players[seat]
                if not pose.get("revision") or not recorded:
                    samples.append(
                        (max(0, game_time(time, pose) or 0), (pose["x"], pose["y"]))
                    )
        for time, pose in recorded:
            t = game_time(time, pose)
            if t is not None:
                samples.append((max(0, t), (pose["x"], pose["y"])))
        if samples:
            tracks[f"P{seat + 1}"] = Track.from_samples(samples, 2000)

    bot_samples = defaultdict(list)
    for time, snapshot in snapshots:
        for index, pose in enumerate(
            snapshot.get("driving_bots", {}).get("poses", []), 1
        ):
            bot_samples[f"Bot {index}"].append(
                (max(0, game_time(time)), (pose["x"], pose["y"]))
            )
    ledgers = outcome.get("collections")
    if ledgers is None:
        ledgers = [list(ledger.values()) for ledger in state.get("collections", [])]
    collections = {
        f"P{seat}": sorted(entry["server_game_time_ms"] for entry in ledger)
        for seat, ledger in enumerate(ledgers, 1)
    }
    for index, ledger in enumerate(
        state.get("driving_bots", {}).get("collections", []), 1
    ):
        collections[f"Bot {index}"] = sorted(
            entry["server_game_time_ms"] for entry in ledger.values()
        )
    elapsed = game_time(last_event)
    if go_at is None and messages:
        elapsed = max((track.times[-1] for track in tracks.values()), default=0)
    end_ms = (
        duration * 1000
        if session["end_reason"] == "finished"
        else min(duration * 1000, max(0, elapsed))
    )
    for world_id, time, start, native_duration, driver, x, y in bot_positions:
        if world_id != world["world_id"] or (
            started_at is not None
            and not math.isclose(start, started_at, rel_tol=0, abs_tol=1e-6)
        ):
            continue
        # A view's time is on the native session clock, including the live
        # countdown. Convert with its own clock metadata for uncheckpointed views.
        t = (time - start - max(0, native_duration - duration)) * 1000
        if 0 <= t <= end_ms:
            bot_samples[f"Bot {driver.removeprefix('driver:')}"].append((t, (x, y)))
    tracks.update(
        {key: Track.from_samples(samples, 6000) for key, samples in bot_samples.items()}
    )
    return tracks, collections, end_ms


@lru_cache(maxsize=1)
def boundaries():
    return decode((HERE / "conus_boundaries.json").read_text(encoding="utf-8"))["lines"]


@lru_cache(maxsize=6)
def weather_layers(label, canvas_size, duration, coin_radius, coin_bonus):
    return build_world_from_session_dir(
        session_dir_for_label(ROOT / "static", label),
        canvas_size=canvas_size,
        trial_seconds=duration,
        coin_radius=coin_radius,
        coin_bonus=coin_bonus,
    )


def weather_for(world):
    try:
        archive = weather_layers(
            world["session_label"],
            world["canvas_size"],
            world["trial_seconds"],
            world["coin_radius"],
            world["coin_bonus"],
        )
    except RuntimeError as error:
        print(f"Warning: {error}; weather layers omitted", file=sys.stderr)
        return {}
    if any(
        archive[key] != world[key]
        for key in ("projection", "raw_time_min_ms", "raw_time_max_ms")
    ):
        print(
            f"Warning: {world['world_id']} differs from the local weather archive; weather layers omitted",
            file=sys.stderr,
        )
        return {}
    return archive


@lru_cache(maxsize=10)
def archived_chaser_routes(label):
    folder = session_dir_for_label(ROOT / "static", label)
    return {
        track["name"]: [(lat, lon) for _, lat, lon, _ in track["points"]]
        for track in _load_spotter_tracks(folder / "spotters.csv")
    }


def geographic_projection(world):
    p = world["projection"]
    center = world["canvas_size"] / 2
    center_lat = (p["lat_min"] + p["lat_max"]) / 2
    center_lon = (p["lng_min"] + p["lng_max"]) / 2
    scale = p["scale"]
    cos = max(0.2, math.cos(math.radians(p["mid_lat"])))

    def project(lat, lon):
        return (
            center + (lon - center_lon) * cos * scale,
            center - (lat - center_lat) * scale,
        )

    return project


def matching_chaser_routes(world, tracks, archive):
    """Match recorded starting positions exactly; never guess an unmatched route."""
    spawns = defaultdict(set)
    for spot in world.get("spawn_points", []):
        spawns[(spot["x"], spot["y"])].add(spot["name"])
    project = geographic_projection(world)
    routes = {}
    for driver, track in tracks.items():
        names = spawns.get(track.at(0), ())
        if len(names) == 1 and (path := archive.get(next(iter(names)))):
            routes[driver] = [project(*point) for point in path]
    return routes


def map_view(world, tracks, routes=None):
    """Fit the observed drives and full routes at the same map scale."""
    canvas = world["canvas_size"]
    points = [xy for track in tracks.values() for xy in track.points] or [
        (canvas / 2, canvas / 2)
    ]
    if routes:
        points.extend(point for route in routes.values() for point in route)
    xs, ys = zip(*points)
    span = max(canvas * 0.30, 1.25 * max(max(xs) - min(xs), max(ys) - min(ys)))
    if not routes:
        span = min(canvas, span)
    left = (min(xs) + max(xs) - span) / 2
    top = (min(ys) + max(ys) - span) / 2
    if not routes:
        left = min(canvas - span, max(0, left))
        top = min(canvas - span, max(0, top))
    zoom = (SIZE - 1) / span
    p = world["projection"]
    scale = p["scale"]
    cos = max(0.2, math.cos(math.radians(p["mid_lat"])))
    project = geographic_projection(world)

    def xy(x, y):
        return (x - left) * zoom, (y - top) * zoom

    def geo(lat, lon):
        return xy(*project(lat, lon))

    image = Image.new("P", (SIZE, SIZE), MAP)
    image.putpalette(PALETTE)
    draw = ImageDraw.Draw(image)
    for lake in world.get("lake_obstacles", []):
        draw.polygon([xy(*point) for point in lake["points"]], fill=WATER)
    spacing = next(
        (
            degree
            for degree in (0.25, 0.5, 1, 2, 5, 10, 20)
            if degree * scale * zoom * cos >= 34
        ),
        30,
    )
    for lat in range(-90, 91):
        y = geo(lat * spacing, p["lng_min"])[1]
        if 0 <= y < SIZE:
            draw.line((0, y, SIZE, y), fill=GRID)
    for lon in range(-180, 181):
        x = geo(p["lat_min"], lon * spacing)[0]
        if 0 <= x < SIZE:
            draw.line((x, 0, x, SIZE), fill=GRID)
    outlines = [[geo(lat, lon) for lat, lon in line] for line in boundaries()]
    outlines = [
        line
        for line in outlines
        if all(min(axis) < SIZE and max(axis) >= 0 for axis in zip(*line))
    ]
    return image, xy, outlines


def render(path, session, world, tracks, collections, end_ms, fps, speed):
    weather = weather_for(world)
    routes = matching_chaser_routes(
        world, tracks, archived_chaser_routes(world["session_label"]) if weather else {}
    )
    base, xy, outlines = map_view(world, tracks, routes)
    route_colors = {key: 13 + index % 6 for index, key in enumerate(tracks)}
    route_lines = {
        key: [xy(*point) for point in route] for key, route in routes.items()
    }
    sightings = weather.get("storm_points", [])
    zones = [
        (
            zone["eff_ms"],
            zone["exp_ms"],
            zone["event"] == "Tornado Warning",
            [[xy(*point) for point in ring] for ring in zone["polygons"]],
        )
        for zone in weather.get("warnings", [])
    ]
    drops = world.get("reward_targets", [])
    colors = {
        key: WHITE if key.startswith("Bot ") else route_colors[key] for key in tracks
    }
    status = session["end_reason"] or session["status"]
    font = ImageFont.load_default(size=14)
    title = ImageFont.load_default(size=19)

    def frame(t):
        image = base.copy()
        draw = ImageDraw.Draw(image)
        for start, stop, x, y, *_ in sightings:
            if start <= t < stop:
                cx, cy = xy(x, y)
                draw.rectangle((cx - 1, cy - 1, cx + 1, cy + 1), fill=SIGHTING)
        active_zones = []
        for start, stop, likely, rings in sorted(zones, key=lambda zone: zone[2]):
            if start <= t < stop:
                for ring in rings:
                    draw.polygon(ring, fill=LIKELY if likely else POSSIBLE)
                    active_zones.append(
                        (ring, LIKELY_EDGE if likely else POSSIBLE_EDGE)
                    )
        for line in outlines:
            draw.line(line, fill=BORDER)
        for ring, color in active_zones:
            draw.line([*ring, ring[0]], fill=color, width=2)
        for key, line in route_lines.items():
            draw.line(line, fill=route_colors[key], width=1)
        for drop in drops:
            if drop["start_ms"] <= t <= drop["end_ms"]:
                x, y = xy(drop["x"], drop["y"])
                if len(drop.get("line", [])) >= 2:
                    draw.line(
                        [xy(*point) for point in drop["line"]], fill=DROP, width=3
                    )
                draw.polygon(
                    [(x - 5, y), (x, y - 5), (x + 5, y), (x, y + 5)],
                    fill=DROP,
                    outline=WHITE,
                )
        for key, track in tracks.items():
            point = track.at(t)
            if point is None:
                continue
            x, y = xy(*point)
            trail = [
                xy(*pos)
                for i in range(10, -1, -1)
                if (pos := track.at(t - i * 400)) is not None
            ]
            if len(trail) > 1:
                draw.line(trail, fill=colors[key], width=2)
            draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=colors[key], outline=INK)
            draw.text(
                (x + 9, y - 8),
                key,
                font=font,
                fill=INK,
                stroke_width=1,
                stroke_fill=WHITE,
            )
        legend = [
            f"{key}: {bisect_right(collections.get(key, []), t)}" for key in tracks
        ]
        footer = 24 * max(1, math.ceil(len(legend) / 6)) + 27
        if route_lines:
            footer += 19
        result = Image.new("P", (SIZE, SIZE + HEADER + footer), INK)
        result.putpalette(PALETTE)
        result.paste(image, (0, HEADER))
        draw = ImageDraw.Draw(result)
        draw.text(
            (12, 7),
            f"Round {session['id']}  |  {world['session_label']}",
            font=title,
            fill=TEXT,
        )
        seconds = int(t / 1000)
        clock = f"{seconds // 60:02d}:{seconds % 60:02d}"
        fraction = t / (world["trial_seconds"] * 1000)
        raw_ms = world["raw_time_min_ms"] + fraction * (
            world["raw_time_max_ms"] - world["raw_time_min_ms"]
        )
        utc = datetime.fromtimestamp(raw_ms / 1000, timezone.utc).strftime("%H:%M UTC")
        draw.text(
            (12, 36),
            f"{clock} elapsed  |  Weather: {utc}  |  {status.replace('_', ' ')}",
            font=font,
            fill=TEXT,
        )
        for index, (key, text) in enumerate(zip(tracks, legend)):
            x, y = 12 + index % 6 * 97, SIZE + HEADER + 6 + index // 6 * 24
            draw.ellipse((x, y + 4, x + 9, y + 13), fill=colors[key])
            draw.text((x + 14, y), text, font=font, fill=TEXT)
            if key in route_lines:
                draw.line((x + 14, y + 17, x + 45, y + 17), fill=route_colors[key])
        if route_lines:
            draw.text(
                (12, SIZE + HEADER + footer - 42),
                "Thin lines: full recorded chaser routes from matching starts",
                font=font,
                fill=TEXT,
            )
        draw.text(
            (12, SIZE + HEADER + footer - 23),
            "Amber: possible zone   Pink: likely zone   Purple: airdrop",
            font=font,
            fill=TEXT,
        )
        return result

    count = max(1, math.ceil(end_ms * fps / (speed * 1000)))
    times = (end_ms * i / count for i in range(count + 1))
    frames = (frame(t) for t in times)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".gif", delete=False) as file:
        temporary = Path(file.name)
    try:
        next(frames).save(
            temporary,
            save_all=True,
            append_images=frames,
            duration=round(100 / fps) * 10,
            loop=0,
            optimize=False,
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "export", type=Path, help="Name under data/, or a path to the extracted export"
    )
    parser.add_argument(
        "--output", type=Path, help="Default: analysis/gifs/<export-name>"
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=10,
        help="Playback speed multiplier (default: 10)",
    )
    parser.add_argument(
        "--fps", type=int, default=8, help="GIF frames per second (default: 8)"
    )
    args = parser.parse_args()
    if not math.isfinite(args.speed) or args.speed <= 0 or not 1 <= args.fps <= 50:
        parser.error("--speed must be positive and --fps must be 1–50")
    export = args.export if args.export.exists() else ROOT / "data" / args.export
    default_name = (
        export.parent.name if export.name in {"database", "data"} else export.name
    )
    output = args.output or HERE / "gifs" / default_name
    try:
        sessions, definitions, events = load_export(export)
        recorded = load_bot_positions(export, sessions)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"{error}\n")
    if not sessions:
        parser.exit(1, f"No Shared Canvas scored sessions in {export}\n")
    failed = []
    for session_id, session in sorted(sessions.items(), key=lambda item: int(item[0])):
        try:
            world = definitions[session_id]
            tracks, collections, end_ms = reconstruct(
                session, world, events[session_id], recorded.get(session_id, ())
            )
            filename = output / f"round-{int(session_id):04d}.gif"
            render(
                filename,
                session,
                world,
                tracks,
                collections,
                end_ms,
                args.fps,
                args.speed,
            )
        except (KeyError, TypeError, ValueError, OSError) as error:
            failed.append(session_id)
            print(f"Round {session_id}: could not render ({error})", file=sys.stderr)
        else:
            print(filename)
    print(f"Rendered {len(sessions) - len(failed)} of {len(sessions)} sessions.")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
