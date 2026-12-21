"""One row per submission intent. All daily reads use the same date and watermark."""

import csv
import hashlib
import io
import re
import secrets
import sqlite3
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .contracts import Detail, Listing, Overview, Page, Problem, Receipt, Record, Submission
from .db import transaction

MYT = ZoneInfo("Asia/Kuala_Lumpur")
PAGE_SIZE = 4
COLUMNS = "response_id, rating, created_at_utc"
WINDOW = "created_at_utc >= ? AND created_at_utc < ? AND seq <= ?"


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def utc_iso(ms: int) -> str:
    timestamp = datetime.fromtimestamp(ms / 1000, UTC)
    return timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def day_window(day: date) -> tuple[int, int]:
    start = datetime.combine(day, datetime.min.time(), MYT)
    return int(start.timestamp()) * 1000, int((start + timedelta(days=1)).timestamp()) * 1000


def parse_day(value: str | None, *, optional: bool = False) -> date:
    today = datetime.now(MYT).date()
    if value is None and optional:
        return today
    try:
        day = date.fromisoformat(value or "")
    except ValueError:
        day = None
    if not day or day.isoformat() != value or not date(2000, 1, 1) <= day <= today:
        raise Problem(422, "invalid_date", "Choose a valid date up to today.", "date")
    return day


def as_record(row: sqlite3.Row) -> Record:
    return Record(response_id=row["response_id"], rating=row["rating"],
                  created_at_utc=utc_iso(row["created_at_utc"]))


def new_id() -> str:
    return "R-" + secrets.token_hex(8).upper()


def submit(path: Path, request: Submission) -> Receipt:
    # Take the write lock before checking for a replay. A waiting request must
    # see the preceding commit, even when the original response was lost.
    with transaction(path, write=True) as conn:
        existing = conn.execute(
            f"SELECT {COLUMNS} FROM responses WHERE submission_key = ?",
            (request.submission_key,),
        ).fetchone()
        if existing:
            if existing["rating"] != request.rating:
                raise Problem(409, "key_conflict", "This submission conflicts with an earlier rating.")
            return Receipt(**as_record(existing).model_dump(), replayed=True)

        timestamp = now_ms()
        for _ in range(3):
            rid = new_id()
            result = conn.execute(
                """INSERT INTO responses(response_id, submission_key, rating, created_at_utc)
                   VALUES (?, ?, ?, ?) ON CONFLICT(response_id) DO NOTHING""",
                (rid, request.submission_key, request.rating, timestamp),
            )
            if result.rowcount == 1:
                return Receipt(response_id=rid, rating=request.rating,
                               created_at_utc=utc_iso(timestamp), replayed=False)
        raise Problem(503, "id_unavailable", "Try again with the same rating.")


def lookup(path: Path, rid: str) -> Detail:
    if not re.fullmatch(r"R-[0-9A-F]{16}", rid):
        raise Problem(422, "invalid_id", "Enter a complete response ID.", "response_id")
    with transaction(path) as conn:
        row = conn.execute(
            f"SELECT {COLUMNS} FROM responses WHERE response_id = ?", (rid,)
        ).fetchone()
    if not row:
        raise Problem(404, "not_found", "No response found.")
    day = datetime.fromtimestamp(row["created_at_utc"] / 1000, MYT).date()
    return Detail(**as_record(row).model_dump(), business_date=day.isoformat())


def snapshot(conn: sqlite3.Connection, day: date, supplied: str | None = None):
    tag = conn.execute("SELECT db_tag FROM meta").fetchone()[0]
    high = conn.execute("SELECT coalesce(max(seq), 0) FROM responses").fetchone()[0]
    prefix = f"{tag}.{day:%Y%m%d}."
    if supplied is not None:
        if not re.fullmatch(r"[a-f0-9]{8}\.[0-9]{8}\.(0|[1-9][0-9]{0,18})", supplied):
            raise Problem(422, "invalid_snapshot", "Check the snapshot.", "snapshot")
        mark = int(supplied.rsplit(".", 1)[1])
        if not supplied.startswith(prefix) or mark > high:
            raise Problem(409, "snapshot_expired", "Refresh to load a new snapshot.")
        high = mark
    return f"{prefix}{high}", (*day_window(day), high)


def listing(conn, window, total: int, page: int) -> Listing:
    offset = (page - 1) * PAGE_SIZE
    if offset >= total and page != 1:
        raise Problem(422, "invalid_page", "That page is unavailable.", "page")
    rows = conn.execute(
        f"""SELECT {COLUMNS} FROM responses WHERE {WINDOW}
            ORDER BY created_at_utc DESC, seq DESC LIMIT ? OFFSET ?""",
        (*window, PAGE_SIZE, offset),
    )
    return Listing(page=page, page_size=PAGE_SIZE, total=total,
                   items=[as_record(row) for row in rows])


def overview(path: Path, day: date) -> Overview:
    with transaction(path) as conn:
        stamp, window = snapshot(conn, day)
        as_of = utc_iso(now_ms())
        counts = {"Good": 0, "OK": 0, "Poor": 0}
        counts.update(conn.execute(
            f"SELECT rating, count(*) FROM responses WHERE {WINDOW} GROUP BY rating", window
        ))
        total = sum(counts.values())
        first = listing(conn, window, total, 1)
    return Overview(business_date=day.isoformat(), timezone=MYT.key, snapshot=stamp,
                    as_of_utc=as_of, total=total, counts=counts, responses=first)


def page(path: Path, day: date, stamp: str, number: str) -> Page:
    if not re.fullmatch(r"[1-9][0-9]{0,17}", number):
        raise Problem(422, "invalid_page", "Choose a valid page number.", "page")
    with transaction(path) as conn:
        _, window = snapshot(conn, day, stamp)
        total = conn.execute(f"SELECT count(*) FROM responses WHERE {WINDOW}", window).fetchone()[0]
        data = listing(conn, window, total, int(number))
    return Page(business_date=day.isoformat(), snapshot=stamp, **data.model_dump())


def export_day(path: Path, day: date, stamp: str) -> tuple[bytes, dict[str, str]]:
    with transaction(path) as conn:
        _, window = snapshot(conn, day, stamp)
        total = conn.execute(f"SELECT count(*) FROM responses WHERE {WINDOW}", window).fetchone()[0]
        rows = conn.execute(
            f"SELECT response_id, rating FROM responses WHERE {WINDOW} ORDER BY response_id", window
        ).fetchall()
    if len(rows) != total:
        raise Problem(500, "export_failed", "Export failed. Please try again.")
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(["response_id", "rating"])
    writer.writerows(rows)
    data = stream.getvalue().encode("utf-8")
    tag, _, high = stamp.split(".")
    filename = f"responses_{day.isoformat()}_{tag}_{high}.csv"
    return data, {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Row-Count": str(total),
        "X-Snapshot": stamp,
        "X-CSV-SHA256": hashlib.sha256(data).hexdigest(),
    }
