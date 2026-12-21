"""Provision a dedicated application schema and narrowly scoped SQL identities."""
import secrets
from pathlib import Path
import pymysql

USERS = ('survey_api','survey_staff','survey_job')


def bootstrap(socket, admin_password, passwords):
    with pymysql.connect(unix_socket=socket, user='root', password=admin_password,
                         autocommit=True, connect_timeout=10) as db:
        with db.cursor() as c:
            c.execute('CREATE DATABASE IF NOT EXISTS survey DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin')
            c.execute('USE survey')
            for statement in Path(__file__).with_name('schema.sql').read_text().split(';'):
                if statement.strip():
                    c.execute(statement)
            c.execute('INSERT IGNORE INTO meta VALUES(1,%s)', (secrets.token_hex(4),))
            for user in USERS:
                c.execute("CREATE USER IF NOT EXISTS %s@'%%' IDENTIFIED BY %s",(user,passwords[user]))
                c.execute("GRANT SELECT ON survey.meta TO %s@'%%'", (user,))
                if user=='survey_api':
                    c.execute("GRANT UPDATE ON survey.meta TO %s@'%%'", (user,))
                    c.execute("GRANT SELECT, INSERT ON survey.responses TO %s@'%%'",(user,))
                else:
                    c.execute("GRANT SELECT (seq, response_id, rating, created_at_utc) ON survey.responses TO %s@'%%'",(user,))
