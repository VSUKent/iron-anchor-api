from flask import Blueprint, request
from datetime import datetime, timezone
from flask import g
from uuid import UUID

from ..auth import login_required, user
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..services import listings, create_listing
from ..validation import page, payload
from .route_support import valid_key, touch, log

bp = Blueprint("listing_compare", __name__)


@bp.get("/api/listings/compare")
def compare_listings():
    values = request.args.getlist("listing_uuid")
    try:
        values = [str(UUID(value)) for value in values]
    except (ValueError, TypeError, AttributeError):
        return respond("VALIDATION", status=400, message="Each listing_uuid must be a UUID.")
    if len(values) < 2 or len(values) > 4 or len(set(values)) != len(values):
        return respond("VALIDATION", status=400, message="Provide between two and four distinct listing_uuid values.")
    rows = get_db().select("public_listing_search", {"listing_uuid": "in.(" + ",".join(values) + ")"}, limit=4, offset=0)
    photos = get_db().select("public_listing_photos", {"listing_uuid": "in.(" + ",".join(values) + ")"}, limit=80, offset=0, order="display_order.asc")
    by_listing = {}
    for photo in photos:
        by_listing.setdefault(photo.get("listing_uuid"), []).append(photo)
    for row in rows:
        row["photos"] = by_listing.get(row.get("listing_uuid"), [])
    return respond("OK", rows)

@bp.get("/api/listings")
def get_listings():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",listings(request.args,pg[0],pg[1]))
 except Exception as e:log.exception("Listing search failed");return respond("UPSTREAM_ERROR",status=502)
@bp.get("/api/listings/<listing_uuid>")
def get_listing(listing_uuid):
 try:
  rows=get_db().select("public_listing_search",{"listing_uuid":"eq."+listing_uuid,},limit=1)
  if not rows:return respond("NOT_FOUND",status=404)
  data=rows[0]
  photos=get_db().select("public_listing_photos",{"listing_uuid":"eq."+listing_uuid},columns="listing_photo_uuid,storage_path,display_order",limit=20,order="display_order.asc")
  data["photos"]=photos
  uid=user()
  if uid:
   priv=get_db().select("listing_private_details",{"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},columns="description,road_access,water_source,has_electricity,terrain,crops_or_trees",limit=1)
   data["details"]=priv[0] if priv else None
  return respond("OK",data)
 except Exception:log.exception("Listing detail read failed");return respond("UPSTREAM_ERROR",status=502)
@bp.post("/api/listings")
@login_required
def post_listing():
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p:return respond("VALIDATION",status=400)
 try:
  row,created=create_listing(p,g.user_uuid)
  return respond("CREATED" if created else "OK",row,201 if created else 200)
 except ValueError:return respond("VALIDATION",status=400)
 except Exception:log.exception("Listing write failed");return respond("UPSTREAM_ERROR",status=502)
@bp.patch("/api/listings/<listing_uuid>")
@login_required
def patch_listing(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 allowed={"barangay_uuid","land_type_uuid","title","transaction_type","price","price_period","area_value","area_unit","public_latitude","public_longitude","status"}
 if not p or set(p)-allowed:return respond("VALIDATION",status=400)
 if "status" in p and p["status"] not in ("draft","active"):
  return respond("VALIDATION",status=400,message="Owners may only set status to draft or active.")
 db=get_db()
 try:
  filters={"listing_uuid":"eq."+listing_uuid,"owner_uuid":"eq."+g.user_uuid,"archived_at":"is.null"}
  current=db.select("listings",filters,limit=1)
  if not current:return respond("NOT_FOUND",status=404)
  merged={**current[0],**p}
  if merged.get("status")=="active":
   required=("barangay_uuid","land_type_uuid","title","transaction_type","price","area_value","area_unit","public_latitude","public_longitude")
   if any(merged.get(f) is None or (isinstance(merged.get(f),str) and not merged.get(f).strip()) for f in required):
    return respond("VALIDATION",status=400,message="Active listings require complete core fields and a public map pin.")
   photos=db.select("listing_photos",{"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},"listing_photo_uuid",limit=1)
   if not photos:
    return respond("VALIDATION",status=400,message="Active listings require at least one photo.")
  if all(current[0].get(k)==v for k,v in p.items()):return respond("OK",current[0])
  p=touch(p)
  rows=db.update("listings",filters,p)
  return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
 except Exception:log.exception("Listing update failed");return respond("UPSTREAM_ERROR",status=502)
@bp.delete("/api/listings/<listing_uuid>")
@login_required
def delete_listing(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 try:
  stamp=datetime.now(timezone.utc).isoformat()
  rows=get_db().update("listings",{"listing_uuid":"eq."+listing_uuid,"owner_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},{"archived_at":stamp,"updated_at":stamp})
  return respond("DELETED",{"listing_uuid":listing_uuid}) if rows else respond("NOT_FOUND",status=404)
 except Exception:log.exception("Listing deletion failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
