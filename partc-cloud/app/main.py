"""Survey and staff Cloud Run entrypoint."""

import json
import os
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
import sys
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from . import db, survey
from .access import check_access
from .contracts import Detail, Overview, Page, Problem, Receipt, Submission, params, read_submission

API = "/api/v1"
STAFF = API + "/admin"
DIST = db.ROOT / "web" / "dist"


def audit(**fields):
    line = json.dumps({"time": datetime.now(UTC).isoformat(timespec="milliseconds"), **fields})
    print(line, flush=True)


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
    role = os.environ['SERVICE_ROLE']
    if role not in ('public','staff') or os.environ['DB_USER'] != {'public':'survey_api','staff':'survey_staff'}[role]:
        raise RuntimeError('Service role and SQL principal must match')
    hosts = set(os.environ['SERVICE_HOSTS'].split(','))
    audience = os.environ.get('IAP_AUDIENCE')
    allowed = set(filter(None,os.getenv('STAFF_EMAILS','').casefold().split(',')))
    if role=='staff' and (not audience or not allowed):
        raise RuntimeError('Staff identity policy missing')
    path = db.engine()

    @asynccontextmanager
    async def lifespan(app):
        if not (dist / 'index.html').is_file():
            raise RuntimeError('Frontend build missing')
        await run_in_threadpool(db.verify, path)
        audit(event="startup", role=role)
        try:
            yield
        finally:
            path.dispose()
            audit(event="shutdown", role=role)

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
            await run_in_threadpool(check_access, request, role, hosts, audience, allowed)
            if request.method == "GET" and request.scope["path"].startswith(API):
                async for chunk in request.stream():
                    if chunk:
                        raise Problem(400, "unexpected_body", "This request takes no body.")
            response = await call_next(request)
        except Problem as exc:
            response = error_response(request, exc)
        except SQLAlchemyError:
            response = error_response(request, Problem(503,"db_unavailable","Try again in a few seconds."))
            response.headers["Retry-After"] = "3"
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
        audit(role=role, event="request", request_id=request.state.id, method=request.method,
              route=route, status=response.status_code, outcome=request.state.outcome,
              duration_ms=round((time.monotonic() - started) * 1000, 2))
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
    def page(request: Request):
        if role == "staff" and request.url.path == "/":
            return RedirectResponse("/admin", 302)
        if not (dist / "index.html").is_file():
            raise Problem(503, "frontend_missing", "The web app is not available.")
        return FileResponse(dist / "index.html")

    server.mount("/assets", StaticFiles(directory=dist / "assets", check_dir=False))
    return server


if os.getenv("SERVICE_ROLE"):
    app = create_app()
