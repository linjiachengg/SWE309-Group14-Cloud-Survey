#!/bin/sh
# Start only the local server. Initialization is an explicit operation.
set -eu
cd "$(dirname "$0")/.."
umask 077
if [ ! -f web/dist/index.html ]; then
  echo "Build web/dist first." >&2
  exit 1
fi
if [ -z "${PARTC_ADMIN_KEY:-}" ]; then
  mkdir -p runtime
  if [ ! -e runtime/staff.key ]; then
    .venv/bin/python -c 'import secrets; open("runtime/staff.key","x").write(secrets.token_urlsafe(32))'
  fi
  PARTC_ADMIN_KEY="$(cat runtime/staff.key)"
  export PARTC_ADMIN_KEY
  export PARTC_LOCAL_KEY_FILE=1
fi
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port "${PARTC_PORT:-8000}" --workers 1 --no-access-log
