import hmac, logging, os
from flask import Flask, request
from iron_anchor.database import get_db
from iron_anchor.responses import respond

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
  origin=request.headers.get("Origin")
  if not origin:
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

 @app.get("/api/health")
 def health():
  try:
   get_db().select("barangays",{"is_active":"eq.true","archived_at":"is.null"},"barangay_uuid",1)
   return respond("OK",{"status":"ok"})
  except Exception:
   log.exception("Health database check failed")
   return respond("UPSTREAM_ERROR",status=502)




 from importlib import import_module
 for module_name in ("admin_roles", "alerts", "analytics", "catalog", "documents", "favorites", "inquiries", "listings", "moderation", "profiles", "settings"):
  import_module("iron_anchor.features." + module_name).register(app)
 from iron_anchor.sync import register_sync_routes
 register_sync_routes(app)
 return app

app=create_app()
if __name__=="__main__":
 app.run(host="0.0.0.0",port=int(os.getenv("PORT","5000")))
