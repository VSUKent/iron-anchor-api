from datetime import datetime, timezone

from flask import Blueprint, g, request

from ..auth import login_required
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..validation import payload, page
from .route_support import valid_key, log

bp = Blueprint("inquiries", __name__)


@bp.patch("/api/inquiries/<inquiry_uuid>")
@login_required
def update_inquiry(inquiry_uuid):
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 128:
        return respond("VALIDATION", status=400, message="A valid Idempotency-Key header is required.")
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"status"} or payload.get("status") not in ("open", "closed"):
        return respond("VALIDATION", status=400)
    db = get_db()
    filters = {"inquiry_uuid": "eq." + inquiry_uuid, "archived_at": "is.null",
               "or": f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"}
    rows = db.select("inquiries", filters, "inquiry_uuid,sender_uuid,recipient_uuid,status,updated_at", 1, 0)
    if not rows:
        return respond("NOT_FOUND", status=404)
    if rows[0].get("status") == payload["status"]:
        return respond("OK", rows[0])
    result = db.update("inquiries", filters, {"status": payload["status"], "updated_at": datetime.now(timezone.utc).isoformat()})
    return respond("UPDATED", result[0]) if result else respond("NOT_FOUND", status=404)

@bp.post("/api/inquiries")
@login_required
def post_inquiry():
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p or not p.get("listing_uuid"):return respond("VALIDATION",status=400)
 try:
  listing=get_db().select("listings",{"listing_uuid":"eq."+str(p["listing_uuid"]),"status":"eq.active","archived_at":"is.null"},limit=1)
  if not listing:return respond("NOT_FOUND",status=404)
  if listing[0].get("owner_uuid")==g.user_uuid:return respond("VALIDATION",status=400)
  iid=resource_uuid(g.user_uuid,"inquiry.create","inquiry_uuid"); mid=resource_uuid(g.user_uuid,"inquiry.create","inquiry_message_uuid")
  if not iid:return respond("VALIDATION",status=400)
  made=get_db().insert("inquiries",{"inquiry_uuid":iid,"listing_uuid":p["listing_uuid"],"sender_uuid":g.user_uuid,"recipient_uuid":listing[0]["owner_uuid"]},"inquiry_uuid")
  if isinstance(p.get("message"),str) and p["message"].strip():
   get_db().insert("inquiry_messages",{"inquiry_message_uuid":mid,"inquiry_uuid":iid,"sender_uuid":g.user_uuid,"body":p["message"].strip()},"inquiry_message_uuid")
  return respond("CREATED" if made else "OK",made[0] if made else {"inquiry_uuid":iid},201 if made else 200)
 except Exception:log.exception("Inquiry creation failed");return respond("UPSTREAM_ERROR",status=502)
@bp.get("/api/inquiries")
@login_required
def get_inquiries():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:
  f={"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"}
  return respond("OK",get_db().select("inquiries",f,limit=pg[0],offset=pg[1],order="updated_at.desc"))
 except Exception:log.exception("Inquiry read failed");return respond("UPSTREAM_ERROR",status=502)
@bp.post("/api/inquiries/<inquiry_uuid>/messages")
@login_required
def post_message(inquiry_uuid):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p or not isinstance(p.get("body"),str) or not p["body"].strip():return respond("VALIDATION",status=400)
 try:
  db=get_db(); thread=db.select("inquiries",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"},limit=1)
  if not thread:return respond("NOT_FOUND",status=404)
  if thread[0].get("status") != "open":return respond("CONFLICT",status=409,message="This inquiry is closed.")
  mid=resource_uuid(g.user_uuid,"message:"+inquiry_uuid,"inquiry_message_uuid")
  result=db.insert("inquiry_messages",{"inquiry_message_uuid":mid,"inquiry_uuid":inquiry_uuid,"sender_uuid":g.user_uuid,"body":p["body"].strip()},"inquiry_message_uuid")
  return respond("CREATED" if result else "OK",result[0] if result else {"inquiry_message_uuid":mid},201 if result else 200)
 except Exception:log.exception("Inquiry message write failed");return respond("UPSTREAM_ERROR",status=502)
@bp.get("/api/inquiries/<inquiry_uuid>/messages")
@login_required
def get_messages(inquiry_uuid):
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:
  db=get_db(); thread=db.select("inquiries",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"},limit=1)
  if not thread:return respond("NOT_FOUND",status=404)
  return respond("OK",db.select("inquiry_messages",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
 except Exception:log.exception("Inquiry messages read failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
