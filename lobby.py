"""Short-lived pose exchange for participants waiting at the pre-match grouper."""

import json
import time

from dallinger.db import redis_conn
from pydantic import BaseModel, ConfigDict, Field

from .game import GROUPER_ID, LOBBY_CANVAS_SIZE, lobby_spawn_for_participant

PRESENCE_TTL_SECONDS = 2


class LobbyPose(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)

    x: float = Field(ge=0, le=LOBBY_CANVAS_SIZE)
    y: float = Field(ge=0, le=LOBBY_CANVAS_SIZE)
    vx: float
    vy: float
    heading: float


def exchange_pose(participant, pose):
    """Return fresh poses only from the caller's active waiting visit."""
    link = participant.active_barriers.get(GROUPER_ID)
    if link is None:
        return None
    waiters = link.get_waiting_participants()
    if not any(waiter.id == participant.id for waiter in waiters):
        return None

    def key(participant_id):
        return f"shared-canvas:lobby:{link.barrier_instance_id}:{participant_id}"

    player = lobby_spawn_for_participant(participant.id)
    player.update(pose.model_dump(), revision=time.time_ns() // 1_000)
    peer_keys = [key(waiter.id) for waiter in waiters if waiter.id != participant.id]
    with redis_conn.pipeline(transaction=False) as pipe:
        pipe.set(key(participant.id), json.dumps(player), ex=PRESENCE_TTL_SECONDS)
        if peer_keys:
            pipe.mget(peer_keys)
        results = pipe.execute()
    return {
        peer["participant_id"]: peer
        for encoded in (results[1] if peer_keys else [])
        if encoded is not None
        for peer in [json.loads(encoded)]
    }
