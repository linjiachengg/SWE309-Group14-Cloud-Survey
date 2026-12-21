"""Spark integration and offline boundary checks. No live survey or XMDrive credentials."""

import csv
import hashlib
import json
import platform

import pytest

from batch import ratings

A = (ratings.FIXTURES / "A.csv").read_bytes()
B = (ratings.FIXTURES / "B.csv").read_bytes()
MIX = b"response_id,rating\nr01,Good\nr02,OK\nr03,Poor\n"
BUSINESS = b"response_id,rating\nR-0000000000000001,Good\nR-0000000000000002,OK\n"


@pytest.fixture(scope="module")
def spark():
    with ratings.session() as active:
        yield active


def manifest(data=BUSINESS):
    return {
        "filename": "responses_2026-12-17_ed94a02b_2.csv",
        "business_date": "2026-12-17",
        "snapshot": "ed94a02b.20261217.2",
        "as_of_utc": "2026-12-18T01:05:00.000Z",
        "counts": {"Good": 1, "OK": 1, "Poor": 0},
        "total": 2, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
    }


@pytest.mark.parametrize("data", [
    b"", b"id,rating\n", b"rating,response_id\n", b"\xff", MIX + b"\n",
    MIX + b"response_id,rating\n", MIX + b"r04,OK,extra\n", MIX + b"r04\n",
    MIX + b'r04,"G\nood"\n', MIX + b'r04,"G\n',
])
def test_t23_bad_file_structure(data):
    with pytest.raises((ValueError, csv.Error)):
        ratings.parse_csv(data)


def test_t24_preflight_before_spark(tmp_path):
    meta = manifest()
    source = tmp_path / meta["filename"]
    source.write_bytes(BUSINESS)
    verification = source.with_suffix(".json")
    verification.write_text(json.dumps(meta), encoding="utf-8")
    with pytest.raises(ValueError, match="received"):
        ratings.load_source("C", source, verification)
    with pytest.raises(ValueError, match="required"):
        ratings.load_source("local", source, None)
    with pytest.raises(ValueError, match="fixture"):
        ratings.load_source("B", source, None)
    copy = tmp_path / "received" / "download.csv"
    copy.parent.mkdir()
    copy.write_bytes(BUSINESS.replace(b"Good", b"Food"))
    with pytest.raises(ValueError, match="SHA-256"):
        ratings.load_source("C", copy, verification)
    # Synthetic copy in a temporary unit test. Only format, not transfer, is under test.
    copy.write_bytes(BUSINESS)
    assert ratings.load_source("C", copy, verification) == (BUSINESS, meta)


@pytest.mark.parametrize("field,value", [
    ("total", 0), ("counts", {"Good": 2}), ("bytes", -1),
    ("snapshot", "ed94a02b.20261215.2"), ("as_of_utc", "2026-12-17"),
    ("filename", "incorrect.csv"),
])
def test_t24_malformed_manifest(field, value):
    with pytest.raises(ValueError):
        ratings.verify_manifest(BUSINESS, manifest() | {field: value})


def test_t19_smoke(spark, tmp_path):
    environment = ratings.environment(spark)
    assert environment["master"] == "local[2]"
    assert environment["worker_python"] == platform.python_version()
    assert environment["worker_arch"] == platform.machine()
    assert environment["java"].split(".")[0] in {"17", "21"}
    print(environment)
    csv_path = tmp_path / "three.csv"
    csv_path.write_bytes(MIX)
    result, _, _ = ratings.compute(spark, ratings.parse_csv(csv_path.read_bytes()))
    assert result["counts"] == {"Good": 1, "OK": 1, "Poor": 1}
    print(result)


def test_t20_table_two(spark):
    result, audit, _ = ratings.compute(spark, ratings.parse_csv(A))
    assert result["counts"] == {"Good": 5, "OK": 3, "Poor": 2}
    assert [(r.row_number, r.decision) for r in audit if r.decision != "keep"] == [
        (10, "duplicate"), (12, "invalid_rating"),
    ]
    assert result["input_rows"] == 12 and result["valid_rows"] == 11


def test_t21_t22_extension_and_partition_invariance(spark):
    assert B.startswith(A)
    rows = ratings.parse_csv(B)
    single, _, _ = ratings.compute(spark, rows)
    four, audit, plan = ratings.compute(spark, rows, partitions=4)
    assert single["counts"] == four["counts"] == {"Good": 15, "OK": 11, "Poor": 8}
    assert [single[k] for k in ("input_rows", "valid_rows", "counted_rows")] == [40, 37, 34]
    assert four["partition_rows"] == [4, 4, 4, 28]
    assert four["r07_partitions"] == [1, 2]
    assert [r.row_number for r in audit if r.decision == "duplicate"] == [10, 37, 38]
    assert [r.row_number for r in audit if r.decision == "invalid_rating"] == [12, 39, 40]
    assert "Exchange" in plan
    negative, _, _ = ratings.compute(spark, rows, partitions=4, filter_only=True)
    assert negative["counts"] == {"Good": 16, "OK": 12, "Poor": 9}


@pytest.mark.parametrize("reverse", [False, True])
def test_t23_quarantine_all_conflicts(spark, reverse):
    rows = ratings.parse_csv(B + b"r12,Poor\n")
    if reverse:
        rows = [(i, k, v) for i, (_, k, v) in enumerate(reversed(rows), 1)]
    result, audit, _ = ratings.compute(spark, rows, partitions=4)
    assert result["counts"] == {"Good": 14, "OK": 11, "Poor": 8}
    assert result["conflict_ids"] == 1 and result["conflict_rows"] == 3
    assert result["duplicate_rows"] == 2
    assert all(r.decision == "conflict" for r in audit if r.response_id == "r12")


def test_t23_null_whitespace_and_case(spark):
    rows = [(1, "r01", "OK"), (2, "r01", "Gd"), (3, "", "bad"), (4, "r02", None),
            (5, None, "Poor"), (6, "r03", "good"), (7, "r04", " Good"),
            (8, "r05", "OK "), (9, "r06", ""), (10, "r07", "OK")]
    result, audit, _ = ratings.compute(spark, rows)
    assert result["counts"] == {"Good": 0, "OK": 2, "Poor": 0}
    assert result["invalid_rows"] == 8 and result["conflict_ids"] == 0
    assert audit[2].decision == "invalid_id"


def test_t23_empty_csv(spark):
    result, audit, _ = ratings.compute(spark, ratings.parse_csv(b"response_id,rating\n"))
    assert result["counts"] == {"Good": 0, "OK": 0, "Poor": 0}
    assert not audit


def test_t24_snapshot_and_replay(spark, tmp_path):
    meta = manifest()
    env = ratings.environment(spark)
    folders = []
    for _ in range(2):
        result, folder = ratings.analyse(spark, "local", BUSINESS, tmp_path, manifest=meta,
                                         expected=meta["counts"], runtime=env)
        assert "no XMDrive transfer" in result["source"]
        assert result["snapshot"] == meta["snapshot"]
        assert result["counts"] == meta["counts"]
        with (folder / "rows.csv").open() as f:
            assert [r["response_id"] for r in csv.DictReader(f)] == [
                "R-0000000000000001", "R-0000000000000002",
            ]
        folders.append(folder)
    assert folders[0] != folders[1]
    assert (folders[0] / "counts.csv").read_bytes() == (folders[1] / "counts.csv").read_bytes()


def test_t24_guard_rejects_dirty_or_mismatched(spark, tmp_path):
    env = ratings.environment(spark)
    for data in [BUSINESS.replace(b"Good", b"Poor"), BUSINESS + b"R-0000000000000001,Good\n"]:
        with pytest.raises(ValueError, match="No counts.csv"):
            ratings.analyse(spark, "local", data, tmp_path, manifest=manifest(data), runtime=env)
    assert not list(tmp_path.rglob("counts.csv"))


def test_t24_export_matches_database_snapshot(tmp_path, spark, monkeypatch):
    # The offline job itself does not import the backend. Bridge them only in this test.
    from uuid import uuid4
    from app import db, survey
    from app.contracts import Submission

    db.initialize(tmp_path)
    path = db.database_path(tmp_path)
    day = survey.parse_day(None, optional=True)
    monkeypatch.setattr(survey, "now_ms", lambda: survey.day_window(day)[0] + 1000)
    receipts = [survey.submit(path, Submission(rating=r, submission_key=str(uuid4())))
                for r in ratings.RATINGS]
    snap = survey.overview(path, day)
    survey.submit(path, Submission(rating="Good", submission_key=str(uuid4())))
    raw, headers = survey.export_day(path, day, snap.snapshot)
    db_values = snap.model_dump(exclude={"responses", "timezone"})
    meta = dict(filename=headers["Content-Disposition"].split('"')[1], bytes=len(raw),
                sha256=headers["X-CSV-SHA256"], **db_values)
    result, folder = ratings.analyse(spark, "local", raw, tmp_path, manifest=meta,
                                      expected={"Good": 1, "OK": 1, "Poor": 1})
    with (folder / "rows.csv").open() as f:
        counted = {r["response_id"] for r in csv.DictReader(f) if r["decision"] == "keep"}
    assert counted == {row.response_id for row in receipts}
    assert result["counts"] == snap.counts and result["counted_rows"] == 3
    assert survey.overview(path, day).total == 4
