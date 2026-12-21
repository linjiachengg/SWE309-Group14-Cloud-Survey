"""Local survey HTTP boundary, application lifecycle and redacted event log."""

import json
import os
import sqlite3
import sys
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import db, survey
from .access import check_access
from .contracts import Detail, Overview, Page, Problem, Receipt, Submission, params, read_submission

API = "/api/v1"
STAFF = API + "/admin"
DIST = db.ROOT / "web" / "dist"


def audit(log: Path, **fields):
    line = json.dumps({"time": datetime.now(UTC).isoformat(timespec="milliseconds"), **fields})
    try:
        with log.open("a", encoding="utf-8") as stream:
            stream.write(line + "\n")
    except OSError:
        # A log I/O error cannot reverse a successful database commit.
        print("Request log unavailable. Using stderr.", file=sys.stderr)
        print(line, file=sys.stderr)


def error_response(request: Request, exc: Problem) -> JSONResponse:
    request.state.outcome = exc.code
    headers = {}
    if exc.status == 401:
        headers["WWW-Authenticate"] = "Bearer"
    if exc.code == "db_busy":
        headers["Retry-After"] = "1"
    return JSONResponse({
        "error": {
            "code": exc.code, "message": exc.message, "field": exc.field,
            "retryable": exc.status >= 500 and exc.code != "admin_disabled",
        },
        "request_id": request.state.id,
    }, status_code=exc.status, headers=headers)


def create_app(dist: Path = DIST) -> FastAPI:
    runtime = db.runtime_path()
    path = db.database_path(runtime)
    log = runtime / "logs" / "requests.jsonl"
    port = int(os.getenv("PARTC_PORT", "8000"))
    dev = os.getenv("PARTC_DEV") == "1"
    key = os.getenv("PARTC_ADMIN_KEY", "")
    # Only the loopback launcher opts into a four-digit demo PIN from staff.key.
    local_pin = os.getenv("PARTC_LOCAL_KEY_FILE") == "1" and len(key) == 4 and key.isdecimal()
    if (len(key) < 32 and not local_pin) or not key.isascii() or not key.isprintable() or " " in key:
        key = ""

    @asynccontextmanager
    async def lifespan(app):
        if not path.exists():
            raise RuntimeError("Database missing. Run python -m app.db to initialize it.")
        tag = db.verify(path)
        try:
            log.parent.mkdir(mode=0o700, exist_ok=True)
        except OSError:
            # audit() still emits events to stderr if the directory is unavailable.
            print("Cannot create the request log directory.", file=sys.stderr)
        audit(log, event="startup", pid=os.getpid(), db_tag=tag, schema=1, staff_enabled=bool(key))
        if not key:
            print("Staff access disabled. Configure PARTC_ADMIN_KEY.", file=sys.stderr)
        if not (dist / "index.html").is_file():
            print("Frontend unavailable. Build web/dist before opening the UI.", file=sys.stderr)
        yield
        audit(log, event="shutdown", pid=os.getpid(), db_tag=tag)

    server = FastAPI(lifespan=lifespan, openapi_url=None, redirect_slashes=False)

    @server.exception_handler(HTTPException)
    async def unknown(request: Request, exc: HTTPException):
        if exc.status_code == 405:
            error = Problem(405, "method_not_allowed", "That method is not allowed.")
        else:
            error = Problem(404, "not_found", "Page not found.")
        response = error_response(request, error)
        if exc.headers and "Allow" in exc.headers:
            response.headers["Allow"] = exc.headers["Allow"]
        return response

    @server.middleware("http")
    async def request_boundary(request: Request, call_next):
        started = time.monotonic()
        request.state.id = uuid4().hex
        request.state.outcome = "ok"
        try:
            check_access(request, port, dev, key)
            if request.method == "GET" and request.scope["path"].startswith(API):
                async for chunk in request.stream():
                    if chunk:
                        raise Problem(400, "unexpected_body", "This request takes no body.")
            response = await call_next(request)
        except Problem as exc:
            response = error_response(request, exc)
        except sqlite3.Error as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                problem = Problem(503, "db_busy", "The database is busy. Try again.")
            else:
                problem = Problem(503, "db_unavailable", "Responses are unavailable. Try again.")
            response = error_response(request, problem)
        except Exception as exc:
            # Never print the original exception, since framework errors may contain inputs.
            print(f"Request {request.state.id}: {type(exc).__name__}", file=sys.stderr)
            response = error_response(request, Problem(500, "internal_error", "Please try again."))

        response.headers.update({
            "X-Request-ID": request.state.id,
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'; form-action 'self'"
            ),
        })
        route = getattr(request.scope.get("route"), "path", None)
        if not route:
            route = STAFF + "/*" if request.scope["path"].startswith(STAFF) else "unmatched"
        audit(log, event="request", request_id=request.state.id, method=request.method,
              route=route, status=response.status_code, outcome=request.state.outcome,
              duration_ms=round((time.monotonic() - started) * 1000, 2),
              response_id=getattr(request.state, "response_id", None))
        return response

    @server.post(API + "/responses")
    def submit(request: Request, response: Response,
               body: Submission = Depends(read_submission)) -> Receipt:
        params(request)
        receipt = survey.submit(path, body)
        response.status_code = 200 if receipt.replayed else 201
        request.state.outcome = "replayed" if receipt.replayed else "saved"
        request.state.response_id = receipt.response_id
        return receipt

    @server.get(STAFF + "/overview")
    def overview(request: Request) -> Overview:
        args = params(request, "date")
        return survey.overview(path, survey.parse_day(args.get("date"), optional=True))

    @server.get(STAFF + "/responses")
    def listing(request: Request) -> Page:
        args = params(request, "date", "snapshot", "page")
        return survey.page(path, survey.parse_day(args.get("date")), args.get("snapshot", ""),
                           args.get("page", ""))

    @server.get(STAFF + "/responses/{response_id}")
    def detail(response_id: str, request: Request) -> Detail:
        params(request)
        return survey.lookup(path, response_id)

    @server.get(STAFF + "/export.csv")
    def export(request: Request) -> Response:
        args = params(request, "date", "snapshot")
        data, headers = survey.export_day(path, survey.parse_day(args.get("date")),
                                          args.get("snapshot", ""))
        return Response(data, headers=headers, media_type="text/csv")

    @server.get("/")
    @server.get("/survey")
    @server.get("/admin")
    def page():
        if not (dist / "index.html").is_file():
            raise Problem(503, "frontend_missing", "The web app is not available.")
        return FileResponse(dist / "index.html")

    server.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))
    return server


app = create_app()
