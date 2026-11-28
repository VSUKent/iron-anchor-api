from datetime import datetime, timezone

from flask import Blueprint, g, request

from ..auth import login_required
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..validation import payload
from .route_support import valid_key, log

bp = Blueprint("documents", __name__)
MODERATOR_ROLES = {"moderator", "administrator", "system_administrator"}


def _can_moderate(db, actor):
    rows = db.select("user_roles", {"user_uuid": "eq." + actor, "archived_at": "is.null"}, "role", 20, 0)
    return any(row.get("role") in MODERATOR_ROLES for row in rows)


def _owned_or_moderator(db, listing_uuid, actor):
    listings = db.select("listings", {"listing_uuid": "eq." + listing_uuid, "archived_at": "is.null"}, "owner_uuid", 1, 0)
    return bool(listings and listings[0].get("owner_uuid") == actor) or _can_moderate(db, actor)


@bp.get("/api/listings/<listing_uuid>/documents")
@login_required
def get_documents(listing_uuid):
    db = get_db()
    rows = db.select("listing_documents", {"listing_uuid": "eq." + listing_uuid, "archived_at": "is.null"},
                     "listing_document_uuid,listing_uuid,submitted_by_uuid,document_type,storage_path,created_at,updated_at,archived_at", 100, 0, "created_at.desc")
    can_read_all = _owned_or_moderator(db, listing_uuid, g.user_uuid)
    visible = rows if can_read_all else [row for row in rows if row.get("submitted_by_uuid") == g.user_uuid]
    if not visible and not can_read_all and not rows:
        listing = db.select("listings", {"listing_uuid": "eq." + listing_uuid, "archived_at": "is.null"}, "listing_uuid", 1, 0)
        if not listing:
            return respond("NOT_FOUND", status=404)
    return respond("OK", visible)


@bp.delete("/api/listings/<listing_uuid>/documents/<document_uuid>")
@login_required
def archive_document(listing_uuid, document_uuid):
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        return respond("VALIDATION", status=400, message="A valid Idempotency-Key header is required.")
    db = get_db()
    docs = db.select("listing_documents", {"listing_document_uuid": "eq." + document_uuid,
                                            "listing_uuid": "eq." + listing_uuid,
                                            "archived_at": "is.null"}, "submitted_by_uuid", 1, 0)
    if not docs or (docs[0].get("submitted_by_uuid") != g.user_uuid and not _can_moderate(db, g.user_uuid)):
        return respond("FORBIDDEN" if docs else "NOT_FOUND", status=403 if docs else 404)
    stamp = datetime.now(timezone.utc).isoformat()
    rows = db.update("listing_documents", {"listing_document_uuid": "eq." + document_uuid,
                                            "listing_uuid": "eq." + listing_uuid,
                                            "archived_at": "is.null"},
                     {"archived_at": stamp, "updated_at": stamp})
    return respond("DELETED", {"listing_document_uuid": document_uuid}) if rows else respond("NOT_FOUND", status=404)

@bp.post("/api/listings/<listing_uuid>/documents")
@login_required
def add_listing_document(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p or not isinstance(p.get("document_type"),str) or not p["document_type"].strip() or not isinstance(p.get("storage_path"),str) or not p["storage_path"].startswith(listing_uuid+"/"):return respond("VALIDATION",status=400)
 try:
  db=get_db(); owner=db.select("listings",{"listing_uuid":"eq."+listing_uuid,"owner_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},columns="listing_uuid",limit=1)
  if not owner:return respond("NOT_FOUND",status=404)
  row={"listing_document_uuid":resource_uuid(g.user_uuid,"document:"+listing_uuid+":"+p["storage_path"],"listing_document_uuid"),"listing_uuid":listing_uuid,"submitted_by_uuid":g.user_uuid,"document_type":p["document_type"].strip(),"storage_path":p["storage_path"]}
  rows=db.insert("listing_documents",row,"listing_document_uuid")
  return respond("CREATED",rows[0],201) if rows else respond("OK",row)
 except Exception:log.exception("Document registration failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
