"""Real loopback HTTP, separate server processes, one isolated test database."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Barrier
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from app import db


def send(base, path, payload=None, key=None):
    headers = {}
    if payload:
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = Request(base + "/api/v1" + path, data=json.dumps(payload).encode() if payload else None,
                  headers=headers)
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


@contextmanager
def server(runtime, key, cwd):
    # Reserve a private loopback socket until Uvicorn inherits its descriptor.
    sock = socket.socket()
    with sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
        base = "http://127.0.0.1:" + port
        env = {**os.environ, "PARTC_PORT": port, "PARTC_RUNTIME": str(runtime),
               "PARTC_ADMIN_KEY": key, "PARTC_DEV": "0"}
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--no-access-log", "--fd",
             str(sock.fileno()), "--app-dir", str(db.ROOT)],
            env=env, cwd=cwd, pass_fds=(sock.fileno(),),
        )
    try:
        deadline = time.monotonic() + 10
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                status, _ = send(base, "/admin/overview", key=key)
                assert status == 200
                break
            except OSError:
                time.sleep(0.05)
        else:
            raise RuntimeError("Test process did not become ready.")
        yield base
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)
    with socket.socket() as check:
        assert check.connect_ex(("127.0.0.1", int(port))) != 0


def test_t08_parallel_writers(tmp_path):
    runtime = tmp_path / "isolated"
    db.initialize(runtime)
    key = secrets.token_urlsafe(32)
    with server(runtime, key, tmp_path) as base:
        def race(answers):
            ready = Barrier(len(answers))

            def post(answer):
                ready.wait(timeout=5)
                return send(base, "/responses", payload=answer)

            with ThreadPoolExecutor(max_workers=len(answers)) as workers:
                return list(workers.map(post, answers))

        shared = {"rating": "Good", "submission_key": str(uuid4())}
        replies = race([shared] * 10)
        assert sorted(status for status, _ in replies) == [200] * 9 + [201]
        assert len({reply["response_id"] for _, reply in replies}) == 1
        different = race([{"rating": "Good", "submission_key": str(uuid4())} for _ in range(10)])
        assert all(status == 201 for status, _ in different)
        assert len({reply["response_id"] for _, reply in different}) == 10
        conflicting_key = str(uuid4())
        conflict = race([{"rating": choice, "submission_key": conflicting_key}
                         for choice in ["OK", "Poor"]])
        assert sorted(status for status, _ in conflict) == [201, 409]
        with db.transaction(db.database_path(runtime)) as conn:
            count, distinct = conn.execute(
                "SELECT count(*), count(DISTINCT submission_key) FROM responses"
            ).fetchone()
            assert count == distinct == 12


def test_t10_restart_same_records_and_identity(tmp_path):
    runtime = tmp_path / "isolated"
    tag = db.initialize(runtime)
    key = secrets.token_urlsafe(32)
    originals = []
    with server(runtime, key, db.ROOT) as base:
        for choice in ["Good", "OK", "Poor"]:
            body = {"submission_key": str(uuid4()), "rating": choice}
            status, answer = send(base, "/responses", payload=body)
            assert status == 201
            originals.append((body, answer))

    with server(runtime, key, tmp_path) as base:
        for body, original in originals:
            status, detail = send(base, "/admin/responses/" + original["response_id"], key=key)
            assert status == 200
            for field in ["response_id", "rating", "created_at_utc"]:
                assert detail[field] == original[field]
            status, replay = send(base, "/responses", payload=body)
            assert status == 200 and replay == {**original, "replayed": True}

    lines = (runtime / "logs" / "requests.jsonl").read_text().splitlines()
    startup = [event for event in map(json.loads, lines) if event["event"] == "startup"]
    assert len(startup) == 2
    assert startup[0]["pid"] != startup[1]["pid"]
    assert all(event["db_tag"] == tag for event in startup)
