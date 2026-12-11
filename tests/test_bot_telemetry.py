import json
import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from uuid import uuid4

import psycopg2
import pytest
from psycopg2 import sql
from psycopg2.extensions import make_dsn
from redis import Redis
from redis.exceptions import ConnectionError
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from analysis.bot_telemetry import (
    CHANNEL,
    Sampler,
    capture,
    write_samples,
)


def frame(number, now, session_id=9, copies=4):
    view = {
        "type": "realtime_view",
        "session_id": session_id,
        "view": {
            "number": number,
            "time": now,
            "view": {
                "world_id": "session-test",
                "psynet": {"started_at": 2, "duration": 187},
                "advice_target": {"x": 4, "y": 2},
                "players": {
                    "0": {"x": 10, "y": 20},
                    "driver:1": {"vehicle_model": "roof_camera", "x": now, "y": 40},
                },
            },
        },
    }
    return json.dumps({"items": [{"payload": json.dumps(view)}] * copies})


def test_samples_once_per_round_bucket_and_never_saves_humans():
    sampler = Sampler()
    assert list(sampler.samples(frame(1, 1.9))) == []
    assert list(sampler.samples(frame(2, 9.0))) == [
        [(9, "session-test", 2, 9.0, 2, 187, "driver:1", 9.0, 40)]
    ]
    assert list(sampler.samples(frame(3, 9.1))) == []
    assert list(sampler.samples(frame(2, 9.2))) == []
    assert len(list(sampler.samples(frame(4, 9.2)))) == 1
    assert len(list(sampler.samples(frame(1, 9.2, session_id=10)))) == 1


@pytest.fixture
def recorder_database():
    dsn = os.environ.get("BOT_TELEMETRY_TEST_DSN")
    if not dsn:
        pytest.skip("Set BOT_TELEMETRY_TEST_DSN to test against PostgreSQL")
    from analysis.bot_position import BotPosition

    schema = sql.Identifier(f"bot_recorder_test_{uuid4().hex}")
    with closing(psycopg2.connect(dsn)) as conn:
        conn.autocommit = True
        with conn.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
            try:
                cursor.execute(sql.SQL("SET search_path TO {}").format(schema))
                cursor.execute(
                    str(
                        CreateTable(BotPosition.__table__).compile(
                            dialect=postgresql.dialect()
                        )
                    )
                )
                yield make_dsn(dsn, options=f"-c search_path={schema.string}")
            finally:
                cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))


def recorded_times(dsn):
    with closing(psycopg2.connect(dsn)) as conn, conn.cursor() as cursor:
        cursor.execute("SELECT session_time FROM bot_position ORDER BY view_number")
        return [row[0] for row in cursor.fetchall()]


def test_flush_writes_a_transaction_and_restarts_do_not_duplicate(recorder_database):
    batch = next(Sampler().samples(frame(7, 9.5)))
    done = Event()
    done.set()
    for _ in range(2):
        pending = Queue()
        pending.put(batch)
        write_samples(recorder_database, pending, done)
    assert recorded_times(recorder_database) == [9.5]


def test_locked_table_drops_batch_and_later_writes_still_work(
    recorder_database, caplog
):
    sampler = Sampler()
    done = Event()
    done.set()
    pending = Queue()
    with closing(psycopg2.connect(recorder_database)) as conn, conn.cursor() as cursor:
        cursor.execute("LOCK TABLE bot_position IN ACCESS EXCLUSIVE MODE")
        pending.put(next(sampler.samples(frame(7, 9.5))))
        write_samples(recorder_database, pending, done)
    assert "dropped a batch of 1 positions (55P03)" in caplog.text
    pending.put(next(sampler.samples(frame(8, 10.0))))
    write_samples(recorder_database, pending, done)
    assert recorded_times(recorder_database) == [10.0]


def eventually(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except ConnectionError:
            pass
        time.sleep(0.025)
    pytest.fail("Redis recorder did not become ready")


def test_recorder_subscribes_and_drains_on_shutdown(recorder_database):
    executable = shutil.which("redis-server")
    if not executable:
        pytest.skip("redis-server is not installed")
    # Keep the Unix socket path below the platform's length limit.
    with TemporaryDirectory(prefix="bot-recorder-", dir="/tmp") as tmp:
        socket = f"{tmp}/redis.sock"
        server = subprocess.Popen(
            [
                executable,
                "--port",
                "0",
                "--unixsocket",
                socket,
                "--save",
                "",
                "--appendonly",
                "no",
                "--dir",
                tmp,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with Redis(unix_socket_path=socket) as publisher:
                eventually(publisher.ping)
                stop = Event()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    recorder = pool.submit(
                        capture, f"unix://{socket}", recorder_database, stop
                    )
                    try:
                        eventually(lambda: publisher.pubsub_numsub(CHANNEL)[0][1] == 1)
                        for number, now in enumerate([9.0, 9.1, 9.2, 9.3, 9.4], 1):
                            publisher.publish(CHANNEL, frame(number, now))
                        eventually(lambda: len(recorded_times(recorder_database)) == 3)
                    finally:
                        stop.set()
                    recorder.result(timeout=5)
        finally:
            server.terminate()
            server.wait(timeout=5)
    assert recorded_times(recorder_database) == [9, 9.2, 9.4]
