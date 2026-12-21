"""Contract, SQLite and audit regression tests. Only synthetic, temporary data."""

import csv
import hashlib
import io
import json
import os
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app import db, survey
from app.main import create_app

ORIGIN = "http://127.0.0.1:8000"
POST = "/api/v1/responses"
ADMIN = "/api/v1/admin"
OVERVIEW = ADMIN + "/overview"
LIST = ADMIN + "/responses"
EXPORT = ADMIN + "/export.csv"


def submission(rating="Good"):
    return {"submission_key": str(uuid4()), "rating": rating}


@pytest.fixture
def database(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("PARTC_RUNTIME", str(runtime))
    monkeypatch.setenv("PARTC_PORT", "8000")
    monkeypatch.setenv("PARTC_ADMIN_KEY", secrets.token_urlsafe(32))
    monkeypatch.delenv("PARTC_DEV", raising=False)
    db.initialize(runtime)
    return db.database_path(runtime)


@pytest.fixture
def staff(database):
    return {"Authorization": "Bearer " + os.environ["PARTC_ADMIN_KEY"]}


@pytest.fixture
def client(database, tmp_path):
    # No dependency on a Node build or a persistent demo database.
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>Survey</body></html>")
    (dist / "assets" / "test.css").write_text("body{margin:0}")
    with TestClient(create_app(dist), base_url=ORIGIN) as client:
        yield client


def rows(database):
    with closing(db.connect(database)) as conn:
        return conn.execute("SELECT * FROM responses ORDER BY seq").fetchall()


def logs():
    text = (db.runtime_path() / "logs" / "requests.jsonl").read_text()
    return [json.loads(line) for line in text.splitlines()]


def query(overview):
    return {"date": overview["business_date"], "snapshot": overview["snapshot"]}


def test_t01_public_routes_and_initialization(client, database, monkeypatch, tmp_path):
    for url in ["/", "/survey", "/admin", "/assets/test.css"]:
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert os.environ["PARTC_ADMIN_KEY"] not in response.text
    for url in ["/docs", "/openapi.json", "/runtime/db/survey.sqlite3",
                "/logs/requests.jsonl", "/api/v1/missing", "/missing"]:
        assert client.get(url).status_code == 404
    assert client.delete(POST).status_code == 405
    previous = db.verify(database)
    client.post(POST, json=submission())
    monkeypatch.chdir(tmp_path)
    assert db.initialize(db.runtime_path()) == previous
    assert len(rows(database)) == 1


def test_t01_no_silent_creation_or_schema_migration(database):
    runtime = db.runtime_path()
    database.rename(runtime / "moved.sqlite3")
    with pytest.raises(RuntimeError, match="Database missing"):
        with TestClient(create_app()):
            pass
    assert not database.exists()
    db.initialize(runtime)
    with closing(db.connect(database)) as conn:
        conn.execute("DROP INDEX responses_by_time")
    with pytest.raises(RuntimeError, match="schema"):
        db.initialize(runtime)


def test_t02_saved_and_constrained(client, database):
    for rating in ["Good", "OK", "Poor"]:
        answer = submission(rating)
        response = client.post(POST, json=answer)
        assert response.status_code == 201
        saved = rows(database)[-1]
        assert response.json() == {
            "response_id": saved["response_id"], "rating": rating,
            "created_at_utc": survey.utc_iso(saved["created_at_utc"]), "replayed": False,
        }
        assert saved["submission_key"] == answer["submission_key"]
        assert saved["rating"] == rating
    assert len(set(row["response_id"] for row in rows(database))) == 3
    with closing(db.connect(database)) as conn:
        for value in ["GOOD", "Good ", "ok", "Gd", None]:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO responses VALUES (NULL,?,?,?,?)",
                             (survey.new_id(), str(uuid4()), value, 0))
    assert len(rows(database)) == 3


@pytest.mark.parametrize("rating", [
    "Gd", "Bad", "GOOD", "good", "Ok", "ok", "POOR", " Good", "OK ", "Poor\n",
    "", "  ", "Good\u200b", "Ｐｏｏｒ", None, True, 1, [], {},
])
def test_t03_only_three_exact_ratings(client, database, rating):
    response = client.post(POST, json=submission(rating))
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_rating"
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert not rows(database)


def test_t03_missing_and_extra_fields(client, database):
    for body in [{}, {"rating": "Good"}, {"submission_key": str(uuid4())},
                 {**submission(), "extra": "x"}, {**submission(), "created_at_utc": 1},
                 {**submission(), "submission_key": str(uuid4()).upper()},
                 {**submission(), "submission_key": "00000000-0000-0000-0000-000000000000"},
                 {**submission(), "submission_key": str(uuid4()) + "\n"}, ["Good"]]:
        assert client.post(POST, json=body).status_code == 422
    assert not rows(database)


def test_t04_protocol_and_payload_size(client, database, staff):
    headers = {"Content-Type": "application/json"}
    for content in [b"{", b'{"rating":"Good","rating":"Poor"}', b"\xff", b"NaN"]:
        assert client.post(POST, content=content, headers=headers).status_code == 400
    assert client.post(POST, content=b"a" * 4097, headers=headers).status_code == 413
    assert client.post(POST, content=iter([b"a" * 4096, b"b"]), headers=headers).status_code == 413
    assert client.post(POST, content=b"{}", headers={"Content-Type": "text/plain"}).status_code == 415
    assert client.post(POST + "?extra=1", json=submission()).status_code == 422
    assert client.request("GET", OVERVIEW, headers=staff, content=b"bad").status_code == 400
    assert not rows(database)


def test_t05_t06_t07_replay_and_conflict(client, database):
    answer = submission()
    created = client.post(POST, json=answer)
    replay = client.post(POST, json=answer)
    assert created.status_code == 201 and replay.status_code == 200
    assert replay.json() == {**created.json(), "replayed": True}
    assert created.headers["X-Request-ID"] != replay.headers["X-Request-ID"]
    conflict = client.post(POST, json={**answer, "rating": "OK"})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "key_conflict"
    assert "Good" not in conflict.text
    assert [row["rating"] for row in rows(database)] == ["Good"]


def test_t08_response_id_collision(client, database, monkeypatch):
    existing = client.post(POST, json=submission()).json()["response_id"]
    ids = iter([existing, "R-0123456789ABCDEF"])
    monkeypatch.setattr(survey, "new_id", lambda: next(ids))
    assert client.post(POST, json=submission()).json()["response_id"] == "R-0123456789ABCDEF"
    monkeypatch.setattr(survey, "new_id", lambda: existing)
    assert client.post(POST, json=submission()).status_code == 503
    assert len(rows(database)) == 2


def test_t09_t11_write_lock_commit_failure_and_safe_logs(client, database):
    # IMMEDIATE blocks BEGIN IMMEDIATE. A deferred reader lets INSERT finish
    # but blocks COMMIT in SQLite's rollback journal, exercising real rollback.
    for baseline, statement in enumerate(["BEGIN IMMEDIATE", "BEGIN"]):
        answer = submission()
        with closing(db.connect(database)) as blocker:
            blocker.execute(statement)
            blocker.execute("SELECT count(*) FROM responses").fetchone()
            failed = client.post(POST, json=answer)
            assert failed.status_code == 503
            assert failed.headers["Retry-After"] == "1"
            assert failed.json()["error"]["code"] == "db_busy"
            blocker.execute("ROLLBACK")
        assert len(rows(database)) == baseline
        assert client.post(POST, json=answer).status_code == 201
        assert len(rows(database)) == baseline + 1
        assert sum(line.get("request_id") == failed.headers["X-Request-ID"] for line in logs()) == 1


def test_t11_log_redaction(client):
    answer = submission()
    requests = [
        client.post(POST, json=answer),
        client.post(POST, json=submission("Private test payload")),
        client.post(POST, json={**answer, "rating": "Poor"}),
        client.get(OVERVIEW + "?private_secret=1"),
        client.get("/private_secret"),
    ]
    events = [row for row in logs() if row["event"] == "request"]
    assert [row["status"] for row in events] == [201, 422, 409, 401, 404]
    for event, response in zip(events, requests, strict=True):
        assert event["request_id"] == response.headers["X-Request-ID"]
        assert event["duration_ms"] >= 0
    assert events[0]["response_id"] == requests[0].json()["response_id"]
    assert events[0]["outcome"] == "saved"
    assert events[1]["outcome"] == "invalid_rating"
    for secret in [os.environ["PARTC_ADMIN_KEY"], answer["submission_key"], "Good",
                   "Private test payload", "Poor", "private_secret", "127.0.0.1"]:
        assert secret not in json.dumps(events)


def test_t11_log_failure_preserves_commit(client, database, capsys):
    log = db.runtime_path() / "logs" / "requests.jsonl"
    log.rename(log.with_suffix(".bak"))
    log.mkdir()
    assert client.post(POST, json=submission()).status_code == 201
    assert len(rows(database)) == 1
    assert "Using stderr" in capsys.readouterr().err


def test_t11_log_directory_unavailable_at_startup(database, capsys):
    (db.runtime_path() / "logs").write_text("not a directory")
    with TestClient(create_app(), base_url=ORIGIN) as standalone:
        response = standalone.post(POST, json=submission())
        assert response.status_code == 201
    captured = capsys.readouterr().err
    assert "Using stderr" in captured
    assert response.headers["X-Request-ID"] in captured
    assert len(rows(database)) == 1


def test_t12_staff_boundaries(client, staff, database, monkeypatch):
    for url in [OVERVIEW, LIST, LIST + "/wrong", EXPORT]:
        for headers in [{}, {"Authorization": "Bearer bad"}]:
            response = client.get(url, headers=headers)
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == "Bearer"
        assert client.get(url, headers={**staff, "Origin": "https://invalid.example"}).status_code == 403
    for header in [{"Origin": "null"}, {"Origin": "http://127.0.0.1:5173"},
                   {"Host": "invalid.example"}, {"Origin": "http://localhost:8000"}]:
        assert client.post(POST, json=submission(), headers=header).status_code == 403
    assert not rows(database)
    assert client.get(OVERVIEW, headers=staff).status_code == 200
    monkeypatch.delenv("PARTC_ADMIN_KEY")
    with TestClient(create_app(), base_url=ORIGIN) as locked:
        assert locked.get(OVERVIEW, headers=staff).status_code == 503
        assert locked.post(POST, json=submission(), headers={"Origin": ORIGIN}).status_code == 201


def test_t13_t16_lookup_order_pagination_and_export(client, staff, monkeypatch):
    monkeypatch.setattr(survey, "now_ms", lambda: 1735660800000)
    saved = [client.post(POST, json=submission(x)).json() for x in ["OK", "Good", "Poor"] * 2]
    overview = client.get(OVERVIEW, params={"date": "2025-01-01"}, headers=staff).json()
    assert overview["total"] == 6
    assert overview["counts"] == {"Good": 2, "OK": 2, "Poor": 2}
    args = query(overview)
    response = client.get(LIST, params={**args, "page": 2}, headers=staff)
    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 6 and page["page_size"] == 4 and page["page"] == 2
    assert page["snapshot"] == overview["snapshot"]
    together = overview["responses"]["items"] + page["items"]
    assert [r["response_id"] for r in together] == [r["response_id"] for r in reversed(saved)]
    for p in [0, "01", "1.0", 3, "-1"]:
        assert client.get(LIST, params={**args, "page": p}, headers=staff).status_code == 422

    rid = saved[0]["response_id"]
    record = client.get(f"{LIST}/{rid}", headers=staff).json()
    assert record == {**together[-1], "business_date": "2025-01-01"}
    assert client.get(LIST + "/unknown", headers=staff).status_code == 422
    assert client.get(LIST + "/" + survey.new_id(), headers=staff).status_code == 404

    export = client.get(EXPORT, params=args, headers=staff)
    assert export.headers["X-Snapshot"] == args["snapshot"]
    assert export.headers["X-CSV-SHA256"] == hashlib.sha256(export.content).hexdigest()
    assert export.headers["X-Row-Count"] == "6"
    assert export.content.startswith(b"response_id,rating\n") and export.content.endswith(b"\n")
    assert b"\r" not in export.content
    assert list(csv.reader(io.StringIO(export.text)))[1:] == sorted(
        [row["response_id"], row["rating"]] for row in saved
    )
    assert client.get(EXPORT, params={**args, "page": 2}, headers=staff).status_code == 422


def test_t14_t17_empty_and_stable_snapshot(client, staff):
    empty = client.get(OVERVIEW, headers=staff).json()
    assert not empty["responses"]["items"]
    assert empty["counts"] == {"Good": 0, "OK": 0, "Poor": 0}
    client.post(POST, json=submission("OK"))
    client.post(POST, json=submission("OK"))
    before = client.get(OVERVIEW, headers=staff).json()
    assert before["counts"] == {"Good": 0, "OK": 2, "Poor": 0}
    args = query(before)
    first = client.get(EXPORT, params=args, headers=staff)
    client.post(POST, json=submission("Good"))
    repeated = client.get(EXPORT, params=args, headers=staff)
    assert repeated.content == first.content
    assert client.get(LIST, params={**args, "page": "1"}, headers=staff).json()["total"] == 2
    assert client.get(OVERVIEW, headers=staff).json()["total"] == 3
    assert client.get(EXPORT, params=query(empty), headers=staff).content == b"response_id,rating\n"
    tag, day, _ = before["snapshot"].split(".")
    for stamp in [f"{int(tag,16)^1:08x}.{day}.1", f"{tag}.{day}.4", f"{tag}.20000101.1"]:
        invalid = {**args, "snapshot": stamp}
        assert client.get(EXPORT, params=invalid, headers=staff).status_code == 409
    for stamp in ["", "invalid", f"{tag}.{day}.-1"]:
        assert client.get(EXPORT, params={**args, "snapshot": stamp}, headers=staff).status_code == 422


def test_t15_day_boundaries(client, staff, monkeypatch):
    date = datetime(2025, 12, 16, 16, tzinfo=UTC)
    base = int(date.timestamp()) * 1000
    ids = []
    for delta in [-1, 0, 86_399_999, 86_400_000]:
        monkeypatch.setattr(survey, "now_ms", lambda: base + delta)
        ids.append(client.post(POST, json=submission()).json()["response_id"])
    for day, expected in [("16", ids[:1]), ("17", ids[1:3]), ("18", ids[3:])]:
        overview = client.get(OVERVIEW, params={"date": "2025-12-" + day}, headers=staff).json()
        actual = [item["response_id"] for item in overview["responses"]["items"]]
        assert actual == list(reversed(expected))
        export = client.get(EXPORT, params=query(overview), headers=staff)
        assert sorted(expected) == [r["response_id"] for r in csv.DictReader(io.StringIO(export.text))]
    tomorrow = (datetime.now(survey.MYT) + timedelta(days=1)).date().isoformat()
    for day in ["", "2025-02-29", "20250101", "1999-12-31", tomorrow]:
        assert client.get(OVERVIEW, params={"date": day}, headers=staff).status_code == 422
    assert client.get(OVERVIEW + "?date=2025-01-01&date=2025-01-02", headers=staff).status_code == 422


@pytest.mark.parametrize("opt_in, length, status", [(False, 4, 503), (True, 4, 200), (True, 5, 503)])
def test_local_pin_requires_launcher_flag(database, monkeypatch, opt_in, length, status):
    pin = ''.join(secrets.choice('0123456789') for _ in range(length))
    monkeypatch.setenv('PARTC_ADMIN_KEY', pin)
    monkeypatch.setenv('PARTC_LOCAL_KEY_FILE', '1' if opt_in else '0')
    with TestClient(create_app(), base_url=ORIGIN) as client:
        response = client.get(OVERVIEW, headers={'Authorization': 'Bearer ' + pin})
        assert response.status_code == status
        if status == 200:
            assert client.get(OVERVIEW).status_code == 401
            assert client.get(OVERVIEW, headers={'Authorization': 'Bearer wrong'}).status_code == 401
