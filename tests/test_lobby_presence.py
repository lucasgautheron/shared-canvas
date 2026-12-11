"""Verify that pre-match presence is scoped to an active grouper visit."""

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
lobby = importlib.import_module(f"{ROOT.name}.lobby")


def test_pose_exchange_is_ephemeral_and_scoped_to_waiting_visit(monkeypatch):
    class PresenceCache:
        def __init__(self):
            self.values = {}
            self.results = []

        def pipeline(self, *, transaction):
            assert transaction is False
            return self

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.results.clear()

        def set(self, key, value, *, ex):
            assert ex == lobby.PRESENCE_TTL_SECONDS == 2
            self.values[key] = value
            self.results.append(True)

        def mget(self, keys):
            self.results.append([self.values.get(key) for key in keys])

        def execute(self):
            return self.results.copy()

    cache = PresenceCache()
    monkeypatch.setattr(lobby, "redis_conn", cache)
    a = SimpleNamespace(id=1, active_barriers={})
    b = SimpleNamespace(id=2, active_barriers={})
    waiting = [a, b]
    visit = SimpleNamespace(
        barrier_instance_id="visit",
        get_waiting_participants=lambda: waiting,
    )
    a.active_barriers[lobby.GROUPER_ID] = visit
    b.active_barriers[lobby.GROUPER_ID] = visit
    pose = lobby.LobbyPose(x=3, y=5, vx=1, vy=0, heading=0)

    assert lobby.exchange_pose(a, pose) == {}
    peer_a = lobby.exchange_pose(b, pose)[str(a.id)]
    assert (peer_a["x"], peer_a["y"], peer_a["vx"]) == (3, 5, 1)
    assert list(lobby.exchange_pose(a, pose)) == [str(b.id)]

    visit.barrier_instance_id = "next-visit"
    assert lobby.exchange_pose(a, pose) == {}

    waiting.remove(a)
    assert lobby.exchange_pose(a, pose) is None
    b.active_barriers.clear()
    assert lobby.exchange_pose(b, pose) is None


def test_lobby_spawns_fit_the_shared_driving_area():
    for participant_id in range(1, 21):
        spawn = lobby.lobby_spawn_for_participant(participant_id)
        lobby.LobbyPose.model_validate(
            {key: spawn[key] for key in ("x", "y", "vx", "vy", "heading")}
        )
    with pytest.raises(ValidationError):
        lobby.LobbyPose(x=lobby.LOBBY_CANVAS_SIZE + 1, y=0, vx=0, vy=0, heading=0)
