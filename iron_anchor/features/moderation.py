from datetime import datetime, timezone
from flask import Blueprint, g, request
from ..auth import login_required, role_required, user
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..services import listings, create_listing, report
from ..validation import payload, page, items, MAX_BATCH
from .route_support import valid_key, touch, log

bp = Blueprint("moderation", __name__)

@bp.post("/api/reports")
@login_required
def post_report():
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p:return respond("VALIDATION",status=400)
 try:
  row,created=report(p,g.user_uuid);return respond("CREATED" if created else "OK",row,201 if created else 200)
 except ValueError:return respond("VALIDATION",status=400)
 except Exception:log.exception("Report write failed");return respond("UPSTREAM_ERROR",status=502)

@bp.get("/api/reports")
@role_required("moderator","administrator","system_administrator")
def report_queue():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("listing_reports",{"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
 except Exception:log.exception("Report queue read failed");return respond("UPSTREAM_ERROR",status=502)

@bp.get("/api/moderation/listings")
@role_required("moderator","administrator","system_administrator")
def moderation_listings():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 status=request.args.get("status","draft")
 if status not in ("draft","active","hidden","rejected","removed","closed"):return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("listings",{"status":"eq."+status,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
 except Exception:log.exception("Moderation listing read failed");return respond("UPSTREAM_ERROR",status=502)

@bp.patch("/api/moderation/listings/<listing_uuid>")
@role_required("moderator","administrator","system_administrator")
def moderate_listing(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload(); status=p.get("status") if p else None
 if status not in ("active","hidden","rejected","removed","closed"):return respond("VALIDATION",status=400)
 try:
  db=get_db(); filters={"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"}
  current=db.select("listings",filters,limit=1)
  if not current:return respond("NOT_FOUND",status=404)
  if current[0].get("status")==status:return respond("OK",current[0])
  result=db.update("listings",filters,touch({"status":status}))
  return respond("UPDATED",result[0]) if result else respond("NOT_FOUND",status=404)
 except Exception:log.exception("Moderation write failed");return respond("UPSTREAM_ERROR",status=502)

@bp.patch("/api/moderation/listings/<listing_uuid>/verification")
@role_required("moderator","administrator","system_administrator")
def verify_listing(listing_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload(); status=p.get("status") if p else None
 if status not in ("unverified","pending","verified","rejected"):return respond("VALIDATION",status=400)
 db=get_db()
 try:
  listing=db.select("listings",{"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},limit=1)
  if not listing:return respond("NOT_FOUND",status=404)
  if status=="verified":
   documents=db.select("listing_documents",{"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},"listing_document_uuid",limit=1)
   if not documents:return respond("VALIDATION",status=400,message="Supporting documents are required before verification.")
  current=db.select("listing_verifications",{"listing_uuid":"eq."+listing_uuid,"archived_at":"is.null"},limit=1)
  now=datetime.now(timezone.utc).isoformat()
  values={"status":status,"reviewed_by_uuid":g.user_uuid if status in ("verified","rejected") else None,"reviewed_at":now if status in ("verified","rejected") else None,"moderator_note":p.get("moderator_note"),"updated_at":now}
  if current and all(current[0].get(k)==v for k,v in values.items() if k not in ("reviewed_at",)):
   return respond("OK",current[0])
  if current:
   result=db.update("listing_verifications",{"listing_verification_uuid":"eq."+current[0]["listing_verification_uuid"]},values)
  else:
   values.update({"listing_verification_uuid":resource_uuid(g.user_uuid,"verification:"+listing_uuid,"listing_verification_uuid"),"listing_uuid":listing_uuid})
   result=db.insert("listing_verifications",values,"listing_verification_uuid")
  action="verify" if status=="verified" else "unverify" if status=="unverified" else "reject" if status=="rejected" else "verify"
  db.insert("moderation_actions",{"moderation_action_uuid":resource_uuid(g.user_uuid,"verification-action:"+listing_uuid,"moderation_action_uuid"),"listing_uuid":listing_uuid,"moderator_uuid":g.user_uuid,"action":action,"note":p.get("moderator_note")},"moderation_action_uuid")
  return respond("UPDATED",result[0] if result else values)
 except Exception:log.exception("Verification update failed");return respond("UPSTREAM_ERROR",status=502)

@bp.patch("/api/moderation/reports/<report_uuid>")
@role_required("moderator","administrator","system_administrator")
def resolve_report(report_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload(); status=p.get("status") if p else None
 if status not in ("reviewing","resolved","dismissed"):return respond("VALIDATION",status=400)
 try:
  db=get_db(); filters={"listing_report_uuid":"eq."+report_uuid,"archived_at":"is.null"}
  current=db.select("listing_reports",filters,limit=1)
  if not current:return respond("NOT_FOUND",status=404)
  reviewed=status in ("resolved","dismissed")
  values={"status":status,"reviewed_by_uuid":g.user_uuid if reviewed else None,"reviewed_at":datetime.now(timezone.utc).isoformat() if reviewed else None,"resolution_note":p.get("resolution_note"),"updated_at":datetime.now(timezone.utc).isoformat()}
  if current[0].get("status")==status and current[0].get("resolution_note")==values["resolution_note"]:return respond("OK",current[0])
  result=db.update("listing_reports",filters,values)
  action="resolve_report" if status=="resolved" else "dismiss_report" if status=="dismissed" else None
  if action:
   db.insert("moderation_actions",{"moderation_action_uuid":resource_uuid(g.user_uuid,"report-action:"+report_uuid,"moderation_action_uuid"),"listing_report_uuid":report_uuid,"moderator_uuid":g.user_uuid,"action":action,"note":p.get("resolution_note")},"moderation_action_uuid")
  return respond("UPDATED",result[0]) if result else respond("NOT_FOUND",status=404)
 except Exception:log.exception("Report moderation failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
