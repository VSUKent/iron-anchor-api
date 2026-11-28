from datetime import datetime, timezone
from flask import Blueprint, g, request
from ..auth import login_required, role_required, user
from ..database import get_db
from ..idempotency import resource_uuid
from ..responses import respond
from ..services import listings, create_listing, report
from ..validation import payload, page, items, MAX_BATCH
from .route_support import valid_key, touch, log

bp = Blueprint("catalog", __name__)

@bp.get("/api/barangays")
def barangays():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("barangays",{"is_active":"eq.true","archived_at":"is.null"},"barangay_uuid,name,slug",*pg,order="name.asc"))
 except Exception:log.exception("Barangay lookup failed");return respond("UPSTREAM_ERROR",status=502)

@bp.get("/api/land-types")
def land_types():
 pg=page()
 if not pg:return respond("VALIDATION",status=400)
 try:return respond("OK",get_db().select("land_types",{"is_active":"eq.true","archived_at":"is.null"},"land_type_uuid,name,slug",*pg,order="name.asc"))
 except Exception:log.exception("Land type lookup failed");return respond("UPSTREAM_ERROR",status=502)

@bp.post("/api/admin/barangays")
@role_required("administrator","system_administrator")
def create_barangay():
 return create_catalog_item("barangays","barangay_uuid")

@bp.post("/api/admin/land-types")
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

@bp.patch("/api/admin/<catalog>/<item_uuid>")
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
  rows=db.update(table,filters,touch(p))
  return respond("UPDATED",rows[0]) if rows else respond("NOT_FOUND",status=404)
 except Exception:log.exception("Catalog update failed");return respond("UPSTREAM_ERROR",status=502)


def register(app):
    app.register_blueprint(bp)
