"""MySQL via the Cloud Run managed socket, or a private Unix socket during tests."""
import os
from contextlib import contextmanager
from pathlib import Path
from sqlalchemy import create_engine, URL
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]


def engine() -> Engine:
    user = os.environ['DB_USER']
    socket = os.environ['DB_SOCKET']
    if os.getenv("K_SERVICE") or os.getenv("CLOUD_RUN_JOB"):
        if not socket.startswith('/cloudsql/') or not os.getenv('DB_PASSWORD') or user=='root':
            raise RuntimeError('Cloud SQL configuration is incomplete')
    return create_engine(URL.create('mysql+pymysql', username=user, password=os.environ['DB_PASSWORD'],
                        database='survey', query={'unix_socket':socket, 'charset':'utf8mb4'}),
                         pool_size=3, max_overflow=0, pool_timeout=5, pool_pre_ping=True,
                         pool_recycle=300, isolation_level='REPEATABLE READ', hide_parameters=True,
                         connect_args={'connect_timeout':8,'read_timeout':15,'write_timeout':10})


@contextmanager
def transaction(pool: Engine, *, write: bool = False):
    with pool.begin() as conn:
        if write:
            # All writers acquire the same single-row lock before assigning a sequence.
            # A published high watermark can never include a late-committing earlier ID.
            conn.exec_driver_sql('SELECT db_tag FROM meta WHERE singleton=1 FOR UPDATE').one()
        yield conn


def verify(pool):
    with transaction(pool) as conn:
        conn.exec_driver_sql('SELECT response_id, rating, created_at_utc FROM responses LIMIT 0')
        return conn.exec_driver_sql('SELECT db_tag FROM meta WHERE singleton=1').scalar_one()
