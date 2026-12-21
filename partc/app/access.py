"""Restrict the demo to its loopback origin. Admin access is never implicit."""

import secrets

from fastapi import Request

from .contracts import Problem


def check_access(request: Request, port: int, dev: bool, key: str) -> None:
    hosts = {f"127.0.0.1:{port}"}
    if dev:
        hosts.add("127.0.0.1:5173")
    origin = request.headers.getlist("origin")
    host = request.headers.getlist("host")
    if (len(host) != 1 or host[0] not in hosts
            or (origin and (len(origin) != 1 or origin[0] not in {"http://" + h for h in hosts}))):
        raise Problem(403, "forbidden", "This origin is not allowed.")

    if request.scope["path"].startswith("/api/v1/admin"):
        if not key:
            raise Problem(503, "admin_disabled", "Staff access is unavailable.")
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or not secrets.compare_digest(headers[0].encode(), b"Bearer " + key.encode()):
            raise Problem(401, "unauthorized", "Check your access key.")
