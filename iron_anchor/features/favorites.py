from datetime import datetime, timezone
from flask import Blueprint, g, request
from ..auth import login_required, role_required, user
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..services import listings, create_listing, report
from ..validation import payload, page, items, MAX_BATCH
from .route_support import valid_key, touch, log

bp = Blueprint("favorites", __name__)

@bp.get("/api/favorites")
@login_required
def get_favorites():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("favorites",{"user_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.desc"))
 except Exception:log.exception("Favorites read failed");return respond("UPSTREAM_ERROR",status=502)

@bp.post("/api/favorites")
@login_required
def post_favorites():
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload(); rows=items(p)
 if not rows or any(not x.get("listing_uuid") for x in rows):return respond("VALIDATION",status=400)
 try:
  db=get_db(); prepared=[]
  target_ids={str(item["listing_uuid"]) for item in rows}
  active_rows=db.select("listings",{"listing_uuid":"in.("+",".join(sorted(target_ids))+")","status":"eq.active","archived_at":"is.null"},"listing_uuid",limit=len(target_ids))
  active_ids={str(row.get("listing_uuid")) for row in active_rows}
  if target_ids-active_ids:return respond("VALIDATION",status=400,message="Favorites require existing active listings.")
  for item in rows:
   lid=str(item["listing_uuid"]); fid=resource_uuid(g.user_uuid,"favorite:"+lid,"favorite_uuid")
   if not fid:return respond("VALIDATION",status=400)
   prepared.append({"favorite_uuid":fid,"user_uuid":g.user_uuid,"listing_uuid":lid})
  result=db.insert("favorites",prepared,"favorite_uuid")
  return respond("CREATED",result or prepared,201)
 except Exception:log.exception("Favorite batch write failed");return respond("UPSTREAM_ERROR",status=502)

@bp.delete("/api/favorites/<listing_uuid>")
@login_required
def remove_favorite(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 try:
  stamp=datetime.now(timezone.utc).isoformat()
  rows=get_db().update("favorites",{"user_uuid":"eq."+g.user_uuid,"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},{"archived_at":stamp,"updated_at":stamp})
  return respond("DELETED",rows)
 except Exception:log.exception("Favorite delete failed");return respond("UPSTREAM_ERROR",status=502)

@bp.get("/api/alerts")
@login_required
def get_alerts():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("barangay_alerts",{"user_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.desc"))
 except Exception:log.exception("Alert read failed");return respond("UPSTREAM_ERROR",status=502)

@bp.post("/api/alerts")
@login_required
def post_alerts():
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload(); batch=items(p)
 if not batch or any(not x.get("barangay_uuid") for x in batch):return respond("VALIDATION",status=400)
 try:
  db=get_db(); prepared=[]
  target_ids={str(item["barangay_uuid"]) for item in batch}
  active_rows=db.select("barangays",{"barangay_uuid":"in.("+",".join(sorted(target_ids))+")","is_active":"eq.true","archived_at":"is.null"},"barangay_uuid",limit=len(target_ids))
  active_ids={str(row.get("barangay_uuid")) for row in active_rows}
  if target_ids-active_ids:return respond("VALIDATION",status=400,message="Alerts require existing active barangays.")
  for item in batch:
   bid=str(item["barangay_uuid"])
   prepared.append({"barangay_alert_uuid":resource_uuid(g.user_uuid,"alert:"+bid,"barangay_alert_uuid"),"user_uuid":g.user_uuid,"barangay_uuid":bid,"is_enabled":bool(item.get("is_enabled",True))})
  rows=db.insert("barangay_alerts",prepared,"barangay_alert_uuid")
  return respond("CREATED",rows or prepared,201)
 except Exception:log.exception("Alert batch write failed");return respond("UPSTREAM_ERROR",status=502)

@bp.delete("/api/alerts/<barangay_uuid>")
@login_required
def delete_alert(barangay_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 try:
  stamp=datetime.now(timezone.utc).isoformat()
  rows=get_db().update("barangay_alerts",{"user_uuid":"eq."+g.user_uuid,"barangay_uuid":"eq."+barangay_uuid,"archived_at":"is.null"},{"archived_at":stamp,"updated_at":stamp})
  return respond("DELETED",rows)
 except Exception:log.exception("Alert delete failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
