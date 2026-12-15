from .database import get_db
from .idempotency import resource_uuid

PUBLIC_COLS="listing_uuid,barangay_uuid,land_type_uuid,title,transaction_type,price,price_period,area_value,area_unit,public_latitude,public_longitude,verification_status,published_at"


def listings(args, limit, offset):
    filters = {}
    for key in ("barangay_uuid", "land_type_uuid", "transaction_type"):
        if args.get(key):
            filters[key] = "eq." + args[key]

    search_term = (args.get("q") or "").strip()
    if search_term:
        sanitized = search_term.replace("*", "").replace(",", " ").replace("(", " ").replace(")", " ").strip()
        if sanitized:
            filters["title"] = f"ilike.*{sanitized}*"

    and_parts = []
    for min_key, max_key, column in (("min_price", "max_price", "price"), ("min_area", "max_area", "area_value")):
        lower = args.get(min_key)
        upper = args.get(max_key)
        if lower and upper:
            and_parts.append(f"{column}.gte.{lower}")
            and_parts.append(f"{column}.lte.{upper}")
        elif lower:
            filters[column] = "gte." + lower
        elif upper:
            filters[column] = "lte." + upper
    if and_parts:
        filters["and"] = "(" + ",".join(and_parts) + ")"
    rows = get_db().select("public_listing_search", filters, PUBLIC_COLS, limit, offset, "published_at.desc")
    ids = [row.get("listing_uuid") for row in rows if row.get("listing_uuid")]
    if ids:
        photos = get_db().select(
            "public_listing_photos",
            {"listing_uuid": "in.(" + ",".join(ids) + ")"},
            "listing_photo_uuid,listing_uuid,storage_path,display_order",
            limit=max(len(ids) * 10, 50),
            offset=0,
            order="display_order.asc",
        )
        by_listing = {}
        for photo in photos:
            by_listing.setdefault(photo.get("listing_uuid"), []).append(photo)
        for row in rows:
            row["photos"] = by_listing.get(row.get("listing_uuid"), [])
    return rows


def _validate_active_listing_fields(data, photo_count):
    required = ("barangay_uuid", "land_type_uuid", "title", "transaction_type", "price", "area_value", "area_unit", "public_latitude", "public_longitude")
    for field in required:
        val = data.get(field)
        if val is None or (isinstance(val, str) and not val.strip()):
            raise ValueError(f"Active listings require {field}.")
    if photo_count < 1:
        raise ValueError("Active listings require at least one photo.")


def create_listing(payload, actor):
    allowed = ("barangay_uuid", "land_type_uuid", "title", "transaction_type", "price", "price_period", "area_value", "area_unit", "public_latitude", "public_longitude", "status")
    title = payload.get("title")
    status = payload.get("status", "draft")
    if (not isinstance(title, str) or not title.strip() or payload.get("transaction_type") not in ("sale", "rent")
            or payload.get("area_unit") not in ("hectare", "square_meter") or payload.get("price") is None or payload.get("area_value") is None
            or status not in ("draft", "active")):
        raise ValueError("invalid")
    try:
        lat = float(payload["exact_latitude"])
        lon = float(payload["exact_longitude"])
        price = float(payload["price"])
        area = float(payload["area_value"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("invalid")
    if not -90 <= lat <= 90 or not -180 <= lon <= 180 or price < 0 or area <= 0:
        raise ValueError("invalid")
    details = payload.get("details")
    if details is not None and not isinstance(details, dict):
        raise ValueError("invalid")
    photos = payload.get("photos", [])
    if not isinstance(photos, list) or len(photos) > 50 or not all(isinstance(p, dict) for p in photos):
        raise ValueError("invalid")
    data = {key: payload[key] for key in allowed if key in payload}
    data["title"] = title.strip()
    data["owner_uuid"] = actor
    if status == "active":
        _validate_active_listing_fields(data, len(photos))
    data["listing_uuid"] = resource_uuid(actor, "listing.create", "listing_uuid")
    if not data["listing_uuid"]:
        raise ValueError("invalid")
    private = None
    if details:
        private = {key: details[key] for key in ("description", "road_access", "water_source", "has_electricity", "terrain", "crops_or_trees") if key in details}
        if private:
            private.update({"listing_private_details_uuid": resource_uuid(actor, "listing.create", "listing_private_details_uuid"), "listing_uuid": data["listing_uuid"]})
    photo_rows = []
    for index, photo in enumerate(photos):
        path = photo.get("storage_path")
        try:
            order = int(photo.get("display_order", index))
        except (TypeError, ValueError):
            raise ValueError("invalid")
        if not isinstance(path, str) or not path.startswith(data["listing_uuid"] + "/") or order < 0:
            raise ValueError("invalid")
        photo_rows.append({"listing_photo_uuid": resource_uuid(actor, "listing.create.photo:" + path, "listing_photo_uuid"), "listing_uuid": data["listing_uuid"], "storage_path": path, "caption": photo.get("caption"), "display_order": order})
    db = get_db()
    inserted = db.insert("listings", data, "listing_uuid")
    created = bool(inserted)
    if inserted:
        listing = inserted[0]
    else:
        found = db.select("listings", {"listing_uuid": "eq." + data["listing_uuid"], "owner_uuid": "eq." + actor, "archived_at": "is.null"}, limit=1)
        if not found:
            raise RuntimeError("Unable to resolve idempotent request")
        listing = found[0]
    db.insert("listing_locations", {"listing_location_uuid": resource_uuid(actor, "listing.create", "listing_location_uuid"), "listing_uuid": data["listing_uuid"], "exact_latitude": lat, "exact_longitude": lon}, "listing_location_uuid")
    if private:
        db.insert("listing_private_details", private, "listing_private_details_uuid")
    if photo_rows:
        db.insert("listing_photos", photo_rows, "listing_photo_uuid")
    return listing, created


def report(payload, actor):
    listing_uuid = payload.get("listing_uuid")
    if not listing_uuid or not isinstance(payload.get("reason"), str) or not payload["reason"].strip():
        raise ValueError("invalid")
    db = get_db()
    active_listing = db.select(
        "listings",
        {"listing_uuid": "eq." + str(listing_uuid), "status": "eq.active", "archived_at": "is.null"},
        "listing_uuid",
        limit=1,
    )
    if not active_listing:
        raise ValueError("Target listing must exist and be active.")
    report_uuid = resource_uuid(actor, "report.create", "listing_report_uuid")
    if not report_uuid:
        raise ValueError("invalid")
    row = {"listing_report_uuid": report_uuid, "listing_uuid": listing_uuid, "reporter_uuid": actor, "reason": payload["reason"].strip(), "description": payload.get("description")}
    inserted = db.insert("listing_reports", row, "listing_report_uuid")
    return (inserted[0], True) if inserted else ({"listing_report_uuid": report_uuid}, False)

