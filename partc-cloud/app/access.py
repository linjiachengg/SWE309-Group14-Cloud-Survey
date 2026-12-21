"""Route separation and verification of the signed Cloud Run IAP identity."""
import os
import re
import time
from functools import lru_cache
from google.oauth2 import id_token
from google.auth.transport.requests import Request
from fastapi import Request as WebRequest
from .contracts import Problem

CERTS = "https://www.gstatic.com/iap/verify/public_key"


@lru_cache(maxsize=2)
def _keys(window):
    response = Request()(CERTS, method="GET", timeout=5)
    if response.status != 200:
        raise ValueError("Cannot retrieve IAP keys")
    return response


def _fetch(url, **kwargs):
    if url != CERTS:
        raise ValueError("Unexpected key location")
    return _keys(int(time.time() // 300))


def check_identity(token, audience, allowed):
    if not token:
        raise Problem(401, "authentication_required", "Sign in with Google.")
    try:
        claims = id_token.verify_token(token, _fetch, audience=audience, certs_url=CERTS)
    except Exception:
        raise Problem(401, "invalid_identity", "Sign in with Google.") from None
    if (claims.get("iss") != 'https://cloud.google.com/iap' or not claims.get('sub')
            or not allowed or claims.get('email','').casefold() not in allowed):
        raise Problem(403, 'staff_only', 'Staff access is restricted.')


def check_access(request: WebRequest, role, hosts, audience, allowed):
    host = request.headers.get('host', '')
    origin = request.headers.getlist('origin')
    if (not host or request.headers.getlist('host') != [host] or host not in hosts or
            origin and origin != ['https://' + host]):
        raise Problem(403, 'forbidden', 'This origin is not allowed.')
    path = request.scope['path']
    common = path == '/' or path.startswith('/assets/')
    if role == 'public':
        permitted = common or path in ('/survey','/api/v1/responses')
    else:
        permitted = common or path == '/admin' or path.startswith('/api/v1/admin/')
    if not permitted:
        raise Problem(404, 'not_found', 'Page not found.')
    if role == 'staff':
        check_identity(request.headers.get('x-goog-iap-jwt-assertion'), audience, allowed)
