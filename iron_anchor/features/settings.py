from datetime import datetime, timezone
from flask import Blueprint, g, request
from ..auth import login_required, role_required, user
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..services import listings, create_listing, report
from ..validation import payload, page, items, MAX_BATCH
from .route_support import valid_key, touch, log

bp = Blueprint("settings", __name__)

@bp.get("/api/admin/settings")
@role_required("administrator","system_administrator")
def get_settings():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("system_settings",{"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="setting_key.asc"))
 except Exception:log.exception("Settings read failed");return respond("UPSTREAM_ERROR",status=502)

@bp.put("/api/admin/settings/<setting_key>")
@role_required("administrator","system_administrator")
def put_setting(setting_key):
 if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
 p=payload()
 if not p or "setting_value" not in p:return respond("VALIDATION",status=400)
 db=get_db(); filters={"setting_key":"eq."+setting_key,"archived_at":"is.null"}
 try:
  current=db.select("system_settings",filters,limit=1)
  values={"setting_value":p["setting_value"],"updated_by_uuid":g.user_uuid}
  if current:
   if current[0].get("setting_value")==p["setting_value"]:return respond("OK",current[0])
   rows=db.update("system_settings",filters,touch(values))
   return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
  values.update({"system_setting_uuid":resource_uuid(g.user_uuid,"setting:"+setting_key,"system_setting_uuid"),"setting_key":setting_key})
  rows=db.insert("system_settings",values,"system_setting_uuid")
  return respond("CREATED",rows[0],201) if rows else respond("OK",values)
 except Exception:log.exception("Setting write failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
