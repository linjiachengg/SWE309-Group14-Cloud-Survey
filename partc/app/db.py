"""File-backed SQLite storage. Only the explicit initializer may create a file."""

import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")


def runtime_path() -> Path:
    return (ROOT / os.getenv("PARTC_RUNTIME", "runtime")).resolve()


def database_path(runtime: Path) -> Path:
    return runtime / "db" / "survey.sqlite3"


def connect(path: Path) -> sqlite3.Connection:
    # mode=rw prevents silently opening an empty database after a move or typo.
    conn = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=2, autocommit=True)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def transaction(path: Path, *, write: bool = False):
    with closing(connect(path)) as conn:
        conn.execute("PRAGMA synchronous = FULL")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise


def schema_signature(conn: sqlite3.Connection) -> list[str]:
    return [row[0] for row in conn.execute(
        "SELECT sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    )]


def verify(path: Path) -> str:
    # Compare constraints and indexes as well as column names, without migrating.
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA)
        expected = schema_signature(reference)
    with transaction(path, write=True) as conn:
        if (conn.execute("PRAGMA user_version").fetchone()[0] != 1
                or schema_signature(conn) != expected):
            raise RuntimeError("Unexpected database schema. Check the selected runtime.")
        if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Database integrity check failed. Restore a verified backup.")
        row = conn.execute("SELECT db_tag FROM meta WHERE singleton = 1").fetchone()
        if row is None:
            raise RuntimeError("Database identity missing.")
        return row["db_tag"]


def initialize(runtime: Path) -> str:
    path = database_path(runtime)
    runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.mkdir(mode=0o700, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return verify(path)
    os.close(fd)
    with closing(connect(path)) as conn:
        conn.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
        conn.execute("INSERT INTO meta VALUES (1, ?)", (secrets.token_hex(4),))
        conn.execute("COMMIT")
    return verify(path)


if __name__ == "__main__":
    print(f"Database ready (schema 1, tag {initialize(runtime_path())}).")
