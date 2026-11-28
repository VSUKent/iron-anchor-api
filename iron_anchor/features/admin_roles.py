from datetime import datetime, timezone

from flask import Blueprint, g, request

from ..auth import role_required
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond

bp = Blueprint("admin_roles", __name__)
VALID_ROLES = {"system_administrator", "administrator", "moderator"}


def _now():
    return datetime.now(timezone.utc).isoformat()


@bp.get("/api/admin/users/<user_uuid>/roles")
@role_required("system_administrator")
def get_user_roles(user_uuid):
    rows = get_db().select("user_roles", {"user_uuid": "eq." + user_uuid, "archived_at": "is.null"},
                           "user_role_uuid,user_uuid,role,created_by,created_at,updated_at,archived_at", 20, 0)
    return respond("OK", rows)


@bp.put("/api/admin/users/<user_uuid>/roles/<role>")
@role_required("system_administrator")
def assign_user_role(user_uuid, role):
    if role not in VALID_ROLES:
        return respond("VALIDATION", status=400)
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        return respond("VALIDATION", status=400, message="A valid Idempotency-Key header is required.")
    db = get_db()
    current = db.select("user_roles", {"user_uuid": "eq." + user_uuid, "role": "eq." + role, "archived_at": "is.null"}, limit=1)
    if current:
        return respond("OK", current[0])
    stamp = _now()
    row = {"user_role_uuid": resource_uuid(g.user_uuid, f"role.assign:{user_uuid}:{role}", "user_role_uuid"),
           "user_uuid": user_uuid, "role": role, "created_by": g.user_uuid, "created_at": stamp,
           "updated_at": stamp, "archived_at": None}
    rows = db.insert("user_roles", row, "user_role_uuid")
    return respond("CREATED", rows[0] if rows else row, 201)


@bp.delete("/api/admin/users/<user_uuid>/roles/<role>")
@role_required("system_administrator")
def revoke_user_role(user_uuid, role):
    if role not in VALID_ROLES:
        return respond("VALIDATION", status=400)
    stamp = _now()
    rows = get_db().update("user_roles", {"user_uuid": "eq." + user_uuid, "role": "eq." + role, "archived_at": "is.null"},
                           {"archived_at": stamp, "updated_at": stamp})
    return respond("DELETED", rows)


def register(app):
    app.register_blueprint(bp)
