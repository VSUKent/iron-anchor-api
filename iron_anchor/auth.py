import json
import os
from functools import wraps
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from flask import g, request
from .responses import respond


def _verify_supabase_jwt(token):
    base_url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    api_key = (os.getenv("SUPABASE_KEY") or os.getenv("SUPABASE_PUBLISHABLE_KEY") or "").strip()
    if not base_url or not api_key or "." not in token:
        return None
    req = Request(
        f"{base_url}/auth/v1/user",
        headers={
            "Authorization": f"Bearer {token}",
            "apikey": api_key,
            "Accept": "application/json",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=5) as resp:
            if resp.status != 200:
                return None
            body = json.loads(resp.read().decode("utf-8"))
            uid = body.get("id")
            return str(uid) if uid else None
    except (HTTPError, URLError, TimeoutError, ValueError, OSError):
        return None


def user():
    cached = getattr(g, "_resolved_user_uuid", None)
    if cached is not None:
        return cached or None
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        g._resolved_user_uuid = ""
        return None
    token = header[7:].strip()
    if not token:
        g._resolved_user_uuid = ""
        return None
    try:
        mapping = json.loads(os.getenv("SESSION_TOKENS_JSON", "{}"))
    except (ValueError, TypeError):
        mapping = {}
    value = mapping.get(token) if isinstance(mapping, dict) else None
    if not value:
        value = _verify_supabase_jwt(token)
    uid = str(value) if value else ""
    g._resolved_user_uuid = uid
    if uid:
        g.user_uuid = uid
    return uid or None


def login_required(fn):
    @wraps(fn)
    def inner(*a, **kw):
        if not user():
            return respond("UNAUTHORIZED", status=401)
        return fn(*a, **kw)
    return inner


def role_required(*roles):
    def deco(fn):
        @wraps(fn)
        def inner(*a, **kw):
            uid = user()
            if not uid:
                return respond("UNAUTHORIZED", status=401)
            from .database import get_db
            rows = get_db().select("user_roles", {"user_uuid": f"eq.{uid}", "archived_at": "is.null"}, limit=10)
            if not any(x.get("role") in roles for x in rows):
                return respond("FORBIDDEN", status=403)
            return fn(*a, **kw)
        return inner
    return deco

