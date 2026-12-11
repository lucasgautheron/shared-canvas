import csv
import json

import pytest

from analysis.session_gifs import load_bot_positions, load_export, map_view, reconstruct


@pytest.mark.parametrize("lead_in", [0, 5, 7])
def test_replay_alignment_and_export_joins(tmp_path, lead_in):
    database = tmp_path / "database"
    database.mkdir()

    def write(table, records):
        with (database / f"{table}.csv").open("w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=records[0])
            writer.writeheader()
            writer.writerows(records)

    world = {"trial_seconds": 180, "world_id": "session-test"}
    started_at = 2
    go = started_at + lead_in
    state = {
        "psynet": {
            "started_at": started_at,
            "duration": 180 + lead_in,
            "participant_ids": [99, 22],
        },
        "players": [{"x": 40, "y": 80}, {"x": 30, "y": 70}],
        "driving_bots": {"poses": [{"x": 14, "y": 63}]},
    }

    def event(id_, kind, time, *, status="", participant="", payload=None, state=None):
        return {
            "id": id_,
            "session_id": "9",
            "event_type": kind,
            "session_time": time,
            "status": status,
            "name": "",
            "participant_id": participant,
            "payload": json.dumps(payload) if payload else "",
            "state": json.dumps(state) if state else "",
        }

    def position(x):
        return {"type": "position", "message": {"x": x, "y": 80, "game_time_ms": 1050}}

    write(
        "realtime_session",
        [
            {
                "id": "9",
                "game_type": "airdrop_canvas_pair",
                "end_reason": "players_left",
                "outcome": json.dumps(
                    {"collections": [[{"server_game_time_ms": 1200}], []]}
                ),
            }
        ],
    )
    write("sync_group_round", [{"id": "3", "live_game_id": "9"}])
    write("trial", [{"sync_group_round_id": "3", "definition": json.dumps(world)}] * 2)
    write(
        "realtime_event",
        [
            event(1, "checkpoint", go, state=state),
            event(
                2,
                "message",
                go + 1,
                status="accepted",
                participant=99,
                payload=position(50),
            ),
            event(
                3,
                "message",
                go + 1.5,
                status="rejected",
                participant=99,
                payload=position(99),
            ),
            event(4, "end", go + 2),
        ],
    )

    sessions, worlds, events = load_export(tmp_path)
    assert list(sessions) == ["9"]
    assert not load_bot_positions(tmp_path, sessions)
    tracks, collections, end_ms = reconstruct(sessions["9"], worlds["9"], events["9"])
    assert tracks["P1"].at(500) == (45, 80)
    assert tracks["P1"].at(1500) == (50, 80)
    assert tracks["P2"].at(0) == (30, 70)
    assert tracks["Bot 1"].at(0) == (14, 63)
    assert collections["P1"] == [1200]
    assert end_ms == 2000

    samples = [
        ("session-other", go + 0.25, started_at, 180 + lead_in, "driver:1", 99, 99),
        ("session-test", go + 0.25, started_at + 1, 180 + lead_in, "driver:1", 99, 99),
        ("session-test", go - 0.25, started_at, 180 + lead_in, "driver:1", 99, 99),
        ("session-test", go + 0.5, started_at, 180 + lead_in, "driver:1", 25, 30),
        ("session-test", go + 0.75, started_at, 180 + lead_in, "driver:1", 28, 35),
        ("session-test", go + 2.25, started_at, 180 + lead_in, "driver:1", 99, 99),
    ]
    fields = ("world_id", "session_time", "started_at", "duration", "driver_id", "x", "y")
    write(
        "bot_position",
        [
            {"session_id": session, **dict(zip(fields, sample))}
            for session in ("9", "10")
            for sample in samples
        ],
    )
    recorded = load_bot_positions(tmp_path, sessions)
    assert list(recorded) == ["9"]
    tracks, _, _ = reconstruct(sessions["9"], worlds["9"], events["9"], recorded["9"])
    assert tracks["Bot 1"].times == [0, 500, 750]
    assert tracks["Bot 1"].at(0) == (14, 63)  # Round start still comes from checkpoint.
    assert tracks["Bot 1"].at(500) == (25, 30)


def test_policy_basemap_projects_alongside_game_coordinates():
    world = {
        "canvas_size": 640,
        "projection": {
            "scale": 13,
            "mid_lat": 37.5,
            "lat_min": 25,
            "lat_max": 50,
            "lng_min": -125,
            "lng_max": -66,
        },
    }
    image, xy, outlines = map_view(world, {})
    assert image.mode == "P"
    assert xy(320, 320) == pytest.approx((299.5, 299.5))
    assert len(outlines) > 10
    assert all(len(line) >= 2 for line in outlines)
