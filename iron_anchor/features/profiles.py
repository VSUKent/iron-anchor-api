from datetime import datetime, timezone

from flask import Blueprint, g

from ..auth import login_required
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond

bp = Blueprint("profiles", __name__)


def _now():
    return datetime.now(timezone.utc).isoformat()


@bp.get("/api/profile")
@login_required
def get_profile():
    rows = get_db().select(
        "profiles", {"user_uuid": "eq." + g.user_uuid, "archived_at": "is.null"},
        "profile_uuid,user_uuid,display_name,avatar_url,created_by,created_at,updated_at,archived_at", 1, 0,
    )
    return respond("OK", rows[0] if rows else None)


@bp.put("/api/profile")
@login_required
def put_profile():
    from flask import request
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        return respond("VALIDATION", status=400, message="A valid Idempotency-Key header is required.")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) - {"display_name", "avatar_url"}:
        return respond("VALIDATION", status=400)
    for field in ("display_name", "avatar_url"):
        value = payload.get(field)
        if value is not None and not isinstance(value, str):
            return respond("VALIDATION", status=400)
    db = get_db()
    stamp = _now()
    existing = db.select("profiles", {"user_uuid": "eq." + g.user_uuid, "archived_at": "is.null"}, limit=1)
    if existing:
        values = {key: value for key, value in payload.items()}
        if values and all(existing[0].get(key) == value for key, value in values.items()):
            return respond("OK", existing[0])
        if values:
            values["updated_at"] = stamp
            rows = db.update("profiles", {"profile_uuid": "eq." + existing[0]["profile_uuid"], "user_uuid": "eq." + g.user_uuid}, values)
            return respond("UPDATED", rows[0] if rows else existing[0])
        return respond("OK", existing[0])
    profile_uuid = resource_uuid(g.user_uuid, "profile.create", "profile_uuid")
    row = {"profile_uuid": profile_uuid, "user_uuid": g.user_uuid, "created_by": g.user_uuid,
           "created_at": stamp, "updated_at": stamp, **payload}
    rows = db.insert("profiles", row, "profile_uuid")
    if rows:
        return respond("CREATED", rows[0], 201)
    current = db.select("profiles", {"user_uuid": "eq." + g.user_uuid, "archived_at": "is.null"}, limit=1)
    return respond("OK", current[0] if current else row)


def register(app):
    app.register_blueprint(bp)
