import hmac, logging, os
from datetime import datetime, timezone
from flask import Flask, request, g
from iron_anchor.auth import login_required, role_required, user
from iron_anchor.database import get_db
from iron_anchor.idempotency import resource_uuid
from iron_anchor.responses import respond
from iron_anchor.services import listings, create_listing, report
from iron_anchor.validation import payload, page, items, MAX_BATCH

logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
log=logging.getLogger("iron_anchor.api")

def create_app():
 app=Flask(__name__)
 app.config["MAX_CONTENT_LENGTH"]=2*1024*1024
 app.config["JSON_SORT_KEYS"]=False
 @app.before_request
 def cors_preflight():
  if request.method=="OPTIONS":
   return respond("OK",data=None)
 @app.before_request
 def require_web_proxy_key():
  if not request.path.startswith("/api/"):
   return None
  expected=os.getenv("CODE_NAME_WEB_PROXY_KEY", "")
  provided=request.headers.get("X-Code-Name-Web-Proxy-Key", "")
  if (not expected and os.getenv("VERCEL_ENV")) or (expected and not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))):
   return respond("FORBIDDEN",status=403,message="This request is not available.")
 @app.after_request
 def cors_headers(resp):
  resp.headers["X-Code-Name-Api-Proxy-Key"]=os.getenv("CODE_NAME_API_PROXY_KEY", "")
  origin=request.headers.get("Origin")
  allowed={x.strip() for x in os.getenv("CORS_ORIGINS","").split(",") if x.strip()}
  if origin in allowed:
   resp.headers["Access-Control-Allow-Origin"]=origin
   resp.headers["Vary"]="Origin"
   resp.headers["Access-Control-Allow-Headers"]="Authorization,Content-Type,Idempotency-Key"
   resp.headers["Access-Control-Allow-Methods"]="GET,POST,PUT,PATCH,DELETE,OPTIONS"
  return resp
 @app.errorhandler(404)
 def not_found(_):return respond("NOT_FOUND",status=404)
 @app.errorhandler(405)
 def method_not_allowed(_):return respond("VALIDATION",status=405,message="This method is not supported for the route.")
 @app.errorhandler(413)
 def too_large(_):return respond("VALIDATION",status=413)
 @app.errorhandler(Exception)
 def unexpected(exc):
  log.exception("Unhandled API exception",exc_info=exc)
  return respond("UPSTREAM_ERROR",status=502) if isinstance(exc,RuntimeError) else respond("SERVER_ERROR",status=500)

 def valid_key():
  key=request.headers.get("Idempotency-Key","").strip()
  return bool(key and len(key)<=128)
 @app.get("/api/health")
 def health():
  try:
   get_db().select("barangays",{"is_active":"eq.true","archived_at":"is.null"},"barangay_uuid",1)
   return respond("OK",{"status":"ok"})
  except Exception:
   log.exception("Health database check failed")
   return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/listings")
 def get_listings():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",listings(request.args,pg[0],pg[1]))
  except Exception as e:log.exception("Listing search failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/listings/<listing_uuid>")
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
 @app.post("/api/listings")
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
 @app.patch("/api/listings/<listing_uuid>")
 @login_required
 def patch_listing(listing_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload()
  allowed={"barangay_uuid","land_type_uuid","title","transaction_type","price","price_period","area_value","area_unit","public_latitude","public_longitude","status"}
  if not p or set(p)-allowed:return respond("VALIDATION",status=400)
  db=get_db()
  try:
   filters={"listing_uuid":"eq."+listing_uuid,"owner_uuid":"eq."+g.user_uuid,"archived_at":"is.null"}
   current=db.select("listings",filters,limit=1)
   if not current:return respond("NOT_FOUND",status=404)
   if all(current[0].get(k)==v for k,v in p.items()):return respond("OK",current[0])
   rows=db.update("listings",filters,p)
   return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
  except Exception:log.exception("Listing update failed");return respond("UPSTREAM_ERROR",status=502)
 @app.delete("/api/listings/<listing_uuid>")
 @login_required
 def delete_listing(listing_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  try:
   rows=get_db().update("listings",{"listing_uuid":"eq."+listing_uuid,"owner_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},{"archived_at":datetime.now(timezone.utc).isoformat()})
   return respond("DELETED",{"listing_uuid":listing_uuid}) if rows else respond("NOT_FOUND",status=404)
  except Exception:log.exception("Listing deletion failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/barangays")
 def barangays():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("barangays",{"is_active":"eq.true","archived_at":"is.null"},"barangay_uuid,name,slug",*pg,order="name.asc"))
  except Exception:log.exception("Barangay lookup failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/land-types")
 def land_types():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("land_types",{"is_active":"eq.true","archived_at":"is.null"},"land_type_uuid,name,slug",*pg,order="name.asc"))
  except Exception:log.exception("Land type lookup failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/favorites")
 @login_required
 def get_favorites():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("favorites",{"user_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.desc"))
  except Exception:log.exception("Favorites read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.post("/api/favorites")
 @login_required
 def post_favorites():
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload(); rows=items(p)
  if not rows or any(not x.get("listing_uuid") for x in rows):return respond("VALIDATION",status=400)
  try:
   db=get_db(); prepared=[]
   for item in rows:
    lid=str(item["listing_uuid"]); fid=resource_uuid(g.user_uuid,"favorite:"+lid,"favorite_uuid")
    if not fid:return respond("VALIDATION",status=400)
    prepared.append({"favorite_uuid":fid,"user_uuid":g.user_uuid,"listing_uuid":lid})
   result=db.insert("favorites",prepared,"favorite_uuid")
   return respond("CREATED",result or prepared,201)
  except Exception:log.exception("Favorite batch write failed");return respond("UPSTREAM_ERROR",status=502)
 @app.delete("/api/favorites/<listing_uuid>")
 @login_required
 def remove_favorite(listing_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  try:
   rows=get_db().delete("favorites",{"user_uuid":"eq."+g.user_uuid,"listing_uuid":"eq."+listing_uuid})
   return respond("DELETED",rows)
  except Exception:log.exception("Favorite delete failed");return respond("UPSTREAM_ERROR",status=502)

 @app.post("/api/listings/<listing_uuid>/documents")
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
 @app.post("/api/reports")
 @login_required
 def post_report():
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload()
  if not p:return respond("VALIDATION",status=400)
  try:
   row,created=report(p,g.user_uuid);return respond("CREATED" if created else "OK",row,201 if created else 200)
  except ValueError:return respond("VALIDATION",status=400)
  except Exception:log.exception("Report write failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/reports")
 @role_required("moderator","administrator","system_administrator")
 def report_queue():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("listing_reports",{"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
  except Exception:log.exception("Report queue read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.post("/api/inquiries")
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
 @app.get("/api/inquiries")
 @login_required
 def get_inquiries():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:
   f={"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"}
   return respond("OK",get_db().select("inquiries",f,limit=pg[0],offset=pg[1],order="updated_at.desc"))
  except Exception:log.exception("Inquiry read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.post("/api/inquiries/<inquiry_uuid>/messages")
 @login_required
 def post_message(inquiry_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload()
  if not p or not isinstance(p.get("body"),str) or not p["body"].strip():return respond("VALIDATION",status=400)
  try:
   db=get_db(); thread=db.select("inquiries",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"},limit=1)
   if not thread:return respond("NOT_FOUND",status=404)
   mid=resource_uuid(g.user_uuid,"message:"+inquiry_uuid,"inquiry_message_uuid")
   result=db.insert("inquiry_messages",{"inquiry_message_uuid":mid,"inquiry_uuid":inquiry_uuid,"sender_uuid":g.user_uuid,"body":p["body"].strip()},"inquiry_message_uuid")
   return respond("CREATED" if result else "OK",result[0] if result else {"inquiry_message_uuid":mid},201 if result else 200)
  except Exception:log.exception("Inquiry message write failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/inquiries/<inquiry_uuid>/messages")
 @login_required
 def get_messages(inquiry_uuid):
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:
   db=get_db(); thread=db.select("inquiries",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null","or":f"(sender_uuid.eq.{g.user_uuid},recipient_uuid.eq.{g.user_uuid})"},limit=1)
   if not thread:return respond("NOT_FOUND",status=404)
   return respond("OK",db.select("inquiry_messages",{"inquiry_uuid":"eq."+inquiry_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
  except Exception:log.exception("Inquiry messages read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/moderation/listings")
 @role_required("moderator","administrator","system_administrator")
 def moderation_listings():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  status=request.args.get("status","draft")
  if status not in ("draft","active","hidden","rejected","removed","closed"):return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("listings",{"status":"eq."+status,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.asc"))
  except Exception:log.exception("Moderation listing read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.patch("/api/moderation/listings/<listing_uuid>")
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
   result=db.update("listings",filters,{"status":status})
   return respond("UPDATED",result[0]) if result else respond("NOT_FOUND",status=404)
  except Exception:log.exception("Moderation write failed");return respond("UPSTREAM_ERROR",status=502)


 @app.patch("/api/moderation/listings/<listing_uuid>/verification")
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
   values={"status":status,"reviewed_by_uuid":g.user_uuid if status in ("verified","rejected") else None,"reviewed_at":now if status in ("verified","rejected") else None,"moderator_note":p.get("moderator_note")}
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
 @app.patch("/api/moderation/reports/<report_uuid>")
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
   values={"status":status,"reviewed_by_uuid":g.user_uuid if reviewed else None,"reviewed_at":datetime.now(timezone.utc).isoformat() if reviewed else None,"resolution_note":p.get("resolution_note")}
   if current[0].get("status")==status and current[0].get("resolution_note")==values["resolution_note"]:return respond("OK",current[0])
   result=db.update("listing_reports",filters,values)
   action="resolve_report" if status=="resolved" else "dismiss_report" if status=="dismissed" else None
   if action:
    db.insert("moderation_actions",{"moderation_action_uuid":resource_uuid(g.user_uuid,"report-action:"+report_uuid,"moderation_action_uuid"),"listing_report_uuid":report_uuid,"moderator_uuid":g.user_uuid,"action":action,"note":p.get("resolution_note")},"moderation_action_uuid")
   return respond("UPDATED",result[0]) if result else respond("NOT_FOUND",status=404)
  except Exception:log.exception("Report moderation failed");return respond("UPSTREAM_ERROR",status=502)

 @app.post("/api/admin/barangays")
 @role_required("administrator","system_administrator")
 def create_barangay():
  return create_catalog_item("barangays","barangay_uuid")
 @app.post("/api/admin/land-types")
 @role_required("administrator","system_administrator")
 def create_land_type():
  return create_catalog_item("land_types","land_type_uuid")
 def create_catalog_item(table,id_field):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload()
  if not p or not isinstance(p.get("name"),str) or not p["name"].strip() or not isinstance(p.get("slug"),str) or not p["slug"].strip():return respond("VALIDATION",status=400)
  actor=g.user_uuid; row={id_field:resource_uuid(actor,"catalog:"+table,id_field),"name":p["name"].strip(),"slug":p["slug"].strip(),"is_active":bool(p.get("is_active",True))}
  try:
   rows=get_db().insert(table,row,id_field)
   return respond("CREATED",rows[0],201) if rows else respond("OK",row)
  except Exception:log.exception("Catalog create failed");return respond("UPSTREAM_ERROR",status=502)
 @app.patch("/api/admin/<catalog>/<item_uuid>")
 @role_required("administrator","system_administrator")
 def update_catalog_item(catalog,item_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  mapping={"barangays":("barangays","barangay_uuid"),"land-types":("land_types","land_type_uuid")}
  if catalog not in mapping:return respond("NOT_FOUND",status=404)
  p=payload(); allowed={"name","slug","is_active"}
  if not p or set(p)-allowed:return respond("VALIDATION",status=400)
  table,id_field=mapping[catalog]; db=get_db(); filters={id_field:"eq."+item_uuid,"archived_at":"is.null"}
  try:
   current=db.select(table,filters,limit=1)
   if not current:return respond("NOT_FOUND",status=404)
   if all(current[0].get(k)==v for k,v in p.items()):return respond("OK",current[0])
   rows=db.update(table,filters,p)
   return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
  except Exception:log.exception("Catalog update failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/admin/settings")
 @role_required("administrator","system_administrator")
 def get_settings():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("system_settings",{"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="setting_key.asc"))
  except Exception:log.exception("Settings read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.put("/api/admin/settings/<setting_key>")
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
    rows=db.update("system_settings",filters,values)
    return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
   values.update({"system_setting_uuid":resource_uuid(g.user_uuid,"setting:"+setting_key,"system_setting_uuid"),"setting_key":setting_key})
   rows=db.insert("system_settings",values,"system_setting_uuid")
   return respond("CREATED",rows[0],201) if rows else respond("OK",values)
  except Exception:log.exception("Setting write failed");return respond("UPSTREAM_ERROR",status=502)
 @app.get("/api/alerts")
 @login_required
 def get_alerts():
  pg=page()
  if not pg:return respond("VALIDATION",status=400)
  try:return respond("OK",get_db().select("barangay_alerts",{"user_uuid":"eq."+g.user_uuid,"archived_at":"is.null"},limit=pg[0],offset=pg[1],order="created_at.desc"))
  except Exception:log.exception("Alert read failed");return respond("UPSTREAM_ERROR",status=502)
 @app.post("/api/alerts")
 @login_required
 def post_alerts():
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  p=payload(); batch=items(p)
  if not batch or any(not x.get("barangay_uuid") for x in batch):return respond("VALIDATION",status=400)
  try:
   prepared=[]
   for item in batch:
    bid=str(item["barangay_uuid"])
    prepared.append({"barangay_alert_uuid":resource_uuid(g.user_uuid,"alert:"+bid,"barangay_alert_uuid"),"user_uuid":g.user_uuid,"barangay_uuid":bid,"is_enabled":bool(item.get("is_enabled",True))})
   rows=get_db().insert("barangay_alerts",prepared,"barangay_alert_uuid")
   return respond("CREATED",rows or prepared,201)
  except Exception:log.exception("Alert batch write failed");return respond("UPSTREAM_ERROR",status=502)
 @app.delete("/api/alerts/<barangay_uuid>")
 @login_required
 def delete_alert(barangay_uuid):
  if not valid_key():return respond("VALIDATION",status=400,message="A valid Idempotency-Key header is required.")
  try:
   rows=get_db().delete("barangay_alerts",{"user_uuid":"eq."+g.user_uuid,"barangay_uuid":"eq."+barangay_uuid})
   return respond("DELETED",rows)
  except Exception:log.exception("Alert delete failed");return respond("UPSTREAM_ERROR",status=502)
 return app

app=create_app()
if __name__=="__main__":
 app.run(host="0.0.0.0",port=int(os.getenv("PORT","5000")))
