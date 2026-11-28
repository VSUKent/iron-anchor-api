from datetime import datetime, timezone

from flask import Blueprint, g, request

from ..auth import login_required
from ..database import get_db
from ..responses import respond

bp = Blueprint("alerts", __name__)


def _timestamp(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat()


@bp.get("/api/alerts/new-listings")
@login_required
def new_listings():
    try:
        limit = min(max(int(request.args.get("limit", 20)), 1), 100)
        offset = max(int(request.args.get("offset", 0)), 0)
        since = _timestamp(request.args.get("since"))
    except (ValueError, TypeError):
        return respond("VALIDATION", status=400)
    db = get_db()
    subscriptions = db.select("barangay_alerts", {"user_uuid": "eq." + g.user_uuid, "is_enabled": "eq.true", "archived_at": "is.null"},
                              "barangay_uuid", 100, 0)
    barangays = sorted({row["barangay_uuid"] for row in subscriptions if row.get("barangay_uuid")})
    if not barangays:
        return respond("OK", {"items": [], "limit": limit, "offset": offset, "hasMore": False})
    filters = {"status": "eq.active", "archived_at": "is.null", "barangay_uuid": "in.(" + ",".join(barangays) + ")"}
    if since:
        filters["published_at"] = "gte." + since
    rows = db.select("public_listing_search", filters, limit=limit, offset=offset, order="published_at.desc")
    return respond("OK", {"items": rows, "limit": limit, "offset": offset, "hasMore": len(rows) == limit, "since": since})


def register(app):
    app.register_blueprint(bp)
