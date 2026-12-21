"""Provision the private, socket-only test instance. No Cloud credentials used."""
import json
from pathlib import Path
import secrets
from database.bootstrap import bootstrap,USERS

path = Path('.local/test-passwords.json')
if not path.exists():
    with path.open('x') as out:
        path.chmod(0o600)
        json.dump({u: secrets.token_urlsafe(32) for u in USERS},out)
socket = Path('.local/socket-path').read_text().strip()+'/db.sock'
bootstrap(socket,'',json.loads(path.read_text()))
print('MySQL demo schema and three separate roles provisioned')
