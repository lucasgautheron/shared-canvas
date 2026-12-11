"""Sample Shared Canvas bot positions from Redis into the experiment database."""

import argparse
import json
import logging
import math
import os
import signal
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from queue import Empty, Full, Queue
from threading import Event

CHANNEL = "dallinger_realtime_session"
SAMPLE_HZ = 5
LOG = logging.getLogger(__name__)
INSERT = """
INSERT INTO bot_position
    (session_id, world_id, view_number, session_time, started_at, duration, driver_id, x, y)
VALUES %s
ON CONFLICT (session_id, view_number, driver_id) DO NOTHING
"""


class Sampler:
    def __init__(self):
        self.previous = OrderedDict()

    def samples(self, envelope):
        """Yield one batch per sampled view, with no human or private data."""
        for item in json.loads(envelope).get("items", ()):
            payload = json.loads(item["payload"])
            if payload.get("type") != "realtime_view":
                continue
            view = payload["view"]
            state = view.get("view")
            if not isinstance(state, dict):
                continue
            world = state.get("world_id")
            if not isinstance(world, str) or not world.startswith("session-"):
                continue
            clock = state.get("psynet", {})
            started_at, duration = clock.get("started_at"), clock.get("duration")
            if started_at is None or duration is None:
                continue
            session = int(payload["session_id"])
            number, now = view["number"], view["time"]
            bucket = math.floor((now - started_at) * SAMPLE_HZ + 1e-8)
            if bucket < 0:
                continue
            previous_number, previous_bucket = self.previous.get(
                (session, world), (-1, -1)
            )
            if number <= previous_number or bucket <= previous_bucket:
                continue
            bots = [
                (
                    session,
                    world,
                    number,
                    now,
                    started_at,
                    duration,
                    key,
                    pose["x"],
                    pose["y"],
                )
                for key, pose in state.get("players", {}).items()
                if key.startswith("driver:")
                and pose.get("vehicle_model") == "roof_camera"
            ]
            if not bots:
                continue
            self.previous[session, world] = (number, bucket)
            self.previous.move_to_end((session, world))
            if len(self.previous) > 4096:
                self.previous.popitem(last=False)
            yield bots


def write_samples(database_url, pending, done):
    """Write batches on a separate PostgreSQL connection; never block the subscriber."""
    import psycopg2
    from psycopg2.extras import execute_values

    conn = None
    try:
        while not done.is_set() or not pending.empty():
            try:
                rows = pending.get(timeout=0.25)
            except Empty:
                continue
            until = time.monotonic() + 1
            while len(rows) < 4096:
                try:
                    timeout = 0 if done.is_set() else max(0, until - time.monotonic())
                    rows.extend(pending.get(timeout=timeout))
                except Empty:
                    break
                if time.monotonic() >= until:
                    break
            try:
                if conn is None:
                    conn = psycopg2.connect(database_url, connect_timeout=3)
                    conn.autocommit = True
                    with conn.cursor() as cursor:
                        cursor.execute("SET statement_timeout = '1s'")
                        cursor.execute("SET lock_timeout = '200ms'")
                with conn.cursor() as cursor:
                    execute_values(cursor, INSERT, rows, page_size=len(rows))
            except psycopg2.OperationalError as error:
                LOG.warning(
                    "PostgreSQL write failed; dropped a batch of %s positions (%s)",
                    len(rows),
                    error.pgcode or type(error).__name__,
                )
                if conn is not None:
                    conn.close()
                    conn = None
    finally:
        if conn is not None:
            conn.close()


def capture(redis_url, database_url, stop):
    from redis import Redis
    from redis.exceptions import ConnectionError, TimeoutError

    pending = Queue(maxsize=512)
    done = Event()
    sampler = Sampler()
    dropped = 0
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(write_samples, database_url, pending, done)
        try:
            while not stop.is_set():
                if writer.done():
                    writer.result()
                try:
                    with (
                        Redis.from_url(redis_url, socket_connect_timeout=3) as client,
                        client.pubsub(ignore_subscribe_messages=True) as subscriber,
                    ):
                        subscriber.subscribe(CHANNEL)
                        LOG.info("Listening for bot positions")
                        while not stop.is_set() and not writer.done():
                            message = subscriber.get_message(timeout=0.25)
                            if message is None:
                                continue
                            for batch in sampler.samples(message["data"]):
                                try:
                                    pending.put_nowait(batch)
                                except Full:
                                    dropped += 1
                                    if dropped == 1 or dropped % 100 == 0:
                                        LOG.warning(
                                            "Writer backlog: dropped %s views", dropped
                                        )
                except (ConnectionError, TimeoutError):
                    LOG.warning("Redis disconnected; samples may be missing, retrying")
                    stop.wait(1)
        finally:
            done.set()
            writer.result()
            LOG.info(
                "Recorder stopped; %s views dropped due to writer backlog", dropped
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    redis_url = os.environ.get("REDIS_URL")
    database_url = os.environ.get("DATABASE_URL")
    if not redis_url or not database_url:
        parser.error("set REDIS_URL and DATABASE_URL to the experiment's connections")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    stop = Event()

    def on_signal(_signal, _frame):
        stop.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)
    capture(redis_url, database_url, stop)


if __name__ == "__main__":
    main()
