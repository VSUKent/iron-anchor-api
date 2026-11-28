from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import UUID

from flask import request

from .auth import user
from .database import get_db
from .registry import TABLES, ROLE_ADMIN, ROLE_MODERATOR
from .responses import respond
from .codes import CODES

PAGE_MAX = 100
SCOPE_PARENT_MAX = 1000


class ScopeTooLarge(Exception):
    pass


def _actor_roles(db, actor):
    rows = db.select("user_roles", {"user_uuid": "eq." + actor, "archived_at": "is.null"}, "role", 100, 0)
    return {row.get("role") for row in rows}


def _in(values):
    return "in.(" + ",".join(sorted(set(values))) + ")" if values else "in.(__no_visible_rows__)"


def _listing_scope(actor, roles, owner_only=False):
    if (ROLE_MODERATOR & roles) or owner_only:
        if not owner_only:
            return {}
    return {"owner_uuid": "eq." + actor} if owner_only else {"or": f"(owner_uuid.eq.{actor},status.eq.active)"}


def _visible_listing_ids(db, actor, roles, owner_only=False):
    rows = db.select("listings", _listing_scope(actor, roles, owner_only), "listing_uuid", SCOPE_PARENT_MAX + 1, 0)
    if len(rows) > SCOPE_PARENT_MAX:
        raise ScopeTooLarge()
    return {row["listing_uuid"] for row in rows if row.get("listing_uuid")}


def _inquiry_scope(actor, roles):
    if ROLE_MODERATOR & roles:
        return {}
    return {"or": f"(sender_uuid.eq.{actor},recipient_uuid.eq.{actor})"}


def scope_filters(db, spec, actor, roles):
    policy = spec.read_policy
    if policy == "own":
        field = "user_uuid"
        return {field: "eq." + actor}
    if policy == "own_or_admin":
        return {} if ROLE_ADMIN & roles else {"user_uuid": "eq." + actor}
    if policy == "active_or_admin":
        return {} if ROLE_ADMIN & roles else {"and": "(is_active.eq.true,archived_at.is.null)"}
    if policy == "listing_public_owner":
        return _listing_scope(actor, roles)
    if policy == "listing_member":
        if ROLE_MODERATOR & roles:
            return {}
        return {"listing_uuid": _in(_visible_listing_ids(db, actor, roles))}
    if policy == "document_owner_or_moderator":
        if ROLE_MODERATOR & roles:
            return {}
        ids = _visible_listing_ids(db, actor, roles, owner_only=True)
        if not ids:
            return {"submitted_by_uuid": "eq." + actor}
        return {"or": f"(submitted_by_uuid.eq.{actor},listing_uuid.{_in(ids)['listing_uuid']})"}
    if policy == "participants":
        return _inquiry_scope(actor, roles)
    if policy == "message_participants":
        if ROLE_MODERATOR & roles:
            return {}
        inquiries = db.select("inquiries", _inquiry_scope(actor, roles), "inquiry_uuid", SCOPE_PARENT_MAX + 1, 0)
        if len(inquiries) > SCOPE_PARENT_MAX:
            raise ScopeTooLarge()
        return {"inquiry_uuid": _in(row["inquiry_uuid"] for row in inquiries if row.get("inquiry_uuid"))}
    if policy == "reporter_or_moderator":
        return {} if ROLE_MODERATOR & roles else {"reporter_uuid": "eq." + actor}
    if policy == "moderator":
        return {} if ROLE_MODERATOR & roles else None
    if policy == "admin":
        return {} if ROLE_ADMIN & roles else None
    raise ValueError("Unknown registry read policy")


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def _timestamp(value):
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError("Timestamp must be an ISO-8601 string.")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_now():
    return datetime.now(timezone.utc).isoformat()


def _authorized_write(spec, actor, roles, existing, parent_rows, item):
    policy = spec.write_policy
    if policy == "own":
        return existing is None or existing.get("user_uuid") == actor
    if policy == "owner":
        return existing is None or existing.get("owner_uuid") == actor
    if policy == "listing_owner_or_moderator":
        if ROLE_MODERATOR & roles:
            return True
        row = existing or item
        return parent_rows.get("listings", {}).get(str(row.get("listing_uuid")), {}).get("owner_uuid") == actor
    if policy == "document_owner_or_moderator":
        if ROLE_MODERATOR & roles:
            return existing is not None
        if existing:
            return existing.get("submitted_by_uuid") == actor
        row = item
        return parent_rows.get("listings", {}).get(str(row.get("listing_uuid")), {}).get("owner_uuid") == actor
    if policy == "participants":
        if existing:
            return actor in (existing.get("sender_uuid"), existing.get("recipient_uuid"))
        return True
    if policy == "open_participant":
        row = existing or item
        inquiry = parent_rows.get("inquiries", {}).get(str(row.get("inquiry_uuid")))
        return bool(inquiry and inquiry.get("status") == "open" and inquiry.get("archived_at") is None and actor in (inquiry.get("sender_uuid"), inquiry.get("recipient_uuid")))
    if policy == "reporter":
        return existing is None
    if policy == "moderator":
        return bool(ROLE_MODERATOR & roles)
    if policy == "admin":
        return bool(ROLE_ADMIN & roles)
    if policy == "system_admin":
        return "system_administrator" in roles
    return False


def _valid_domain_row(table, row, actor, roles, current, parents):
    if table == "listings":
        if row.get("status", "draft") not in ("draft", "active"):
            return "status is controlled by moderators."
        if row.get("transaction_type") not in (None, "sale", "rent"):
            return "Invalid transaction_type."
        if row.get("area_unit") not in (None, "hectare", "square_meter"):
            return "Invalid area_unit."
        if row.get("price_period") not in (None, "once", "day", "month", "year"):
            return "Invalid price_period."
        if row.get("status") == "active":
            required = ("title", "barangay_uuid", "land_type_uuid", "transaction_type", "price", "area_value", "area_unit", "public_latitude", "public_longitude")
            if any(row.get(key) in (None, "") for key in required):
                return "An active listing needs complete core details and a public map pin."
            if str(row["listing_uuid"]) not in parents.get("photo_listing_ids", set()):
                return "An active listing needs at least one property photo."
    elif table == "listing_verifications":
        if row.get("status") not in ("unverified", "pending", "verified", "rejected"):
            return "Invalid verification status."
        if row.get("status") == "verified":
            if str(row["listing_uuid"]) not in parents.get("document_listing_ids", set()):
                return "Supporting documents are required before verification."
    elif table == "favorites" and current is None:
        listing = parents.get("listings", {}).get(str(row.get("listing_uuid")))
        if not listing or listing.get("status") != "active" or listing.get("archived_at") is not None:
            return "Favorites require an active listing."
    elif table == "barangay_alerts" and current is None:
        barangay = parents.get("barangays", {}).get(str(row.get("barangay_uuid")))
        if not barangay or not barangay.get("is_active") or barangay.get("archived_at") is not None:
            return "Alerts require an active barangay."
    elif table == "inquiries":
        if current is None:
            listing = parents.get("listings", {}).get(row.get("listing_uuid"))
            if not listing or listing.get("status") != "active" or listing.get("archived_at") is not None:
                return "Inquiries require an active listing."
            if listing.get("owner_uuid") == actor:
                return "Owners cannot inquire about their own listings."
            row["sender_uuid"] = actor
            row["recipient_uuid"] = listing.get("owner_uuid")
            row["status"] = "open"
        elif row.get("status", current.get("status")) not in ("open", "closed"):
            return "Invalid inquiry status."
    elif table == "inquiry_messages":
        if not isinstance(row.get("body"), str) or not row["body"].strip():
            return "Message body is required."
    elif table == "listing_reports":
        if not isinstance(row.get("reason"), str) or not row["reason"].strip():
            return "A report reason is required."
        if current is None:
            listing = parents.get("listings", {}).get(row.get("listing_uuid"))
            if not listing or listing.get("status") != "active" or listing.get("archived_at") is not None:
                return "Reports require an active listing."
            row["status"] = "open"
    elif table == "system_settings" and not isinstance(row.get("setting_value"), (dict, list, str, int, float, bool)):
        return "Invalid setting_value."
    return None


def _parent_ids(items, spec):
    requests = {}
    for item in items:
        for column, parent_table in spec.parents.items():
            value = _uuid(item.get(column))
            if value:
                requests.setdefault(parent_table, set()).add(value)
    return requests


def _load_parent_rows(db, requested):
    result = {}
    for table, ids in requested.items():
        parent = TABLES[table]
        rows = db.select(table, {parent.uuid_column: _in(ids)}, ",".join(parent.read_columns), len(ids), 0)
        result[table] = {str(row[parent.uuid_column]): row for row in rows if row.get(parent.uuid_column)}
    return result


def _read_existing(db, spec, items):
    ids = [value for item in items if (value := _uuid(item.get(spec.uuid_column)))]
    if not ids:
        return {}
    rows = db.select(spec.table, {spec.uuid_column: _in(ids)}, ",".join(spec.read_columns), min(len(ids), 100), 0)
    return {str(row[spec.uuid_column]): row for row in rows if row.get(spec.uuid_column)}


def _write_row(spec, item, actor, current, parents):
    incoming = {key: item[key] for key in spec.insert_columns if key in item} if current is None else dict(current)
    if current is None:
        defaults = {
            "listings": {"status": "draft"}, "barangays": {"is_active": True},
            "land_types": {"is_active": True}, "listing_photos": {"display_order": 0},
            "listing_verifications": {"status": "unverified"}, "barangay_alerts": {"is_enabled": True},
        }
        incoming.update({key: value for key, value in defaults.get(spec.table, {}).items() if key not in incoming})
    if current is not None:
        for key in spec.update_columns:
            if key in item:
                incoming[key] = item[key]
    for key, source in spec.server_insert.items():
        if current is None:
            if source == "actor":
                incoming[key] = actor
            elif source == "open":
                incoming[key] = "open"
            elif source == "from_listing_owner":
                parent = parents.get("listings", {}).get(str(incoming.get("listing_uuid")), {})
                incoming[key] = parent.get("owner_uuid")
    for key, source in spec.server_update.items():
        if source == "actor":
            incoming[key] = actor
        elif source == "now_if_reviewed":
            unchanged = current is not None and incoming.get("status") == current.get("status")
            if unchanged:
                incoming["reviewed_by_uuid"] = current.get("reviewed_by_uuid")
                incoming["reviewed_at"] = current.get("reviewed_at")
            elif incoming.get("status") in ("verified", "rejected"):
                incoming["reviewed_by_uuid"] = actor
                incoming["reviewed_at"] = _iso_now()
            else:
                incoming["reviewed_by_uuid"] = None
                incoming["reviewed_at"] = None
    if current is None:
        if "created_at" in spec.read_columns and not incoming.get("created_at"):
            incoming["created_at"] = _iso_now()
        if "updated_at" in spec.read_columns and not incoming.get("updated_at"):
            incoming["updated_at"] = _iso_now()
    return incoming


def _push(table_name):
    spec = TABLES.get(table_name)
    if not spec:
        return respond("NOT_FOUND", status=404)
    actor = user()
    if not actor:
        return respond("UNAUTHORIZED", status=401)
    payload = request.get_json(silent=True)
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) > 100 or any(not isinstance(item, dict) for item in items):
        return respond("VALIDATION", status=400, message="items must be an array of up to 100 row objects.")
    db = get_db()
    roles = _actor_roles(db, actor)
    if not spec.insert_columns and not spec.update_columns:
        return respond("FORBIDDEN", status=403)
    existing = _read_existing(db, spec, items)
    parent_inputs = []
    for item in items:
        key = _uuid(item.get(spec.uuid_column))
        merged = dict(existing.get(key, {}))
        merged.update(item)
        for parent_column in spec.parents:
            if item.get(parent_column):
                merged[parent_column] = _uuid(item.get(parent_column)) or item.get(parent_column)
        parent_inputs.append(merged)
    parent_requests = _parent_ids(parent_inputs, spec)
    parent_rows = _load_parent_rows(db, parent_requests)
    # Publishability checks only need related rows for the corresponding table.
    listing_refs = {value for item in parent_inputs if (value := _uuid(item.get("listing_uuid")))}
    if table_name == "listings":
        listing_refs.update(value for item in parent_inputs if (value := _uuid(item.get(spec.uuid_column))))
    photo_rows = db.select("listing_photos", {"listing_uuid": _in(listing_refs), "archived_at": "is.null"}, "listing_uuid", 100, 0) if table_name == "listings" and listing_refs else []
    doc_rows = db.select("listing_documents", {"listing_uuid": _in(listing_refs), "archived_at": "is.null"}, "listing_uuid", 100, 0) if table_name == "listing_verifications" and listing_refs else []
    parent_rows["photo_listing_ids"] = {str(row["listing_uuid"]) for row in photo_rows if row.get("listing_uuid")}
    parent_rows["document_listing_ids"] = {str(row["listing_uuid"]) for row in doc_rows if row.get("listing_uuid")}
    known_parents = {table: set(rows) for table, rows in parent_rows.items() if table in TABLES}
    candidates = []
    outcomes = []
    seen = set()
    for item in items:
        key = _uuid(item.get(spec.uuid_column))
        if not key:
            outcomes.append({"uuid": item.get(spec.uuid_column), "status": "invalid", "message": "A valid row UUID is required."})
            continue
        if key in seen:
            outcomes.append({"uuid": key, "status": "invalid", "message": "A batch cannot contain the same UUID twice."})
            continue
        seen.add(key)
        current = existing.get(key)
        if not spec.insert_columns and current is None:
            outcomes.append({"uuid": key, "status": "forbidden"})
            continue
        row = _write_row(spec, item, actor, current, parent_rows)
        row[spec.uuid_column] = key
        if current is None:
            required = set(spec.required_on_insert) | set(spec.parents)
            absent = [column for column in required if row.get(column) in (None, "")]
            if absent:
                outcomes.append({"uuid": key, "status": "invalid", "message": "Required fields are missing."})
                continue
        invalid_parent = any(row.get(column) and not _uuid(row.get(column)) for column in spec.parents)
        if invalid_parent:
            outcomes.append({"uuid": key, "status": "invalid", "message": "Parent identifiers must be UUIDs."})
            continue
        for column in spec.parents:
            if row.get(column):
                row[column] = _uuid(row[column])
        missing = []
        for column, parent_table in spec.parents.items():
            parent_id = row.get(column)
            if parent_id and str(parent_id) not in known_parents.get(parent_table, set()):
                missing.append({"table": parent_table, "uuid": str(parent_id)})
        if missing:
            outcomes.append({"uuid": key, "status": "orphan", "missingParents": missing})
            continue
        if not _authorized_write(spec, actor, roles, current, parent_rows, row):
            outcomes.append({"uuid": key, "status": "forbidden"})
            continue
        try:
            change_time = _timestamp(row.get("updated_at"))
            if row.get("archived_at") is not None:
                _timestamp(row.get("archived_at"))
        except (TypeError, ValueError):
            outcomes.append({"uuid": key, "status": "invalid", "message": "Timestamps must be ISO-8601."})
            continue
        if current is not None:
            stored_time = _timestamp(current.get("updated_at"))
            delete_tie = row.get("archived_at") is not None and current.get("archived_at") is None and change_time == stored_time
            if change_time is None or (stored_time is not None and change_time <= stored_time and not delete_tie) or (current.get("archived_at") is not None and row.get("archived_at") is None):
                outcomes.append({"uuid": key, "status": "stored", "row": current})
                continue
        domain_error = _valid_domain_row(table_name, row, actor, roles, current, parent_rows)
        if domain_error:
            outcomes.append({"uuid": key, "status": "invalid", "message": domain_error})
            continue
        candidates.append(row)
        known_parents.setdefault(table_name, set()).add(key)
        if table_name == "listing_photos" and row.get("archived_at") is None:
            parent_rows["photo_listing_ids"].add(str(row.get("listing_uuid")))
        if table_name == "listing_documents" and row.get("archived_at") is None:
            parent_rows["document_listing_ids"].add(str(row.get("listing_uuid")))
    if candidates:
        insert_columns = sorted(set(spec.insert_columns) | set(spec.server_insert) | set(spec.server_update))
        update_columns = sorted(set(spec.update_columns) | set(spec.server_update))
        results = db.sync_upsert(spec.table, spec.uuid_column, insert_columns, update_columns, candidates)
        for row, result in zip(candidates, results or []):
            data = result.get("row_data") or {}
            safe_data = {key: data[key] for key in spec.read_columns if key in data}
            outcomes.append({"uuid": row[spec.uuid_column], "status": result.get("outcome", "synced"), "row": safe_data})
    opcodes = {"synced": CODES["SYNCED"], "stored": CODES["OK"], "orphan": CODES["SYNC_ORPHAN"], "invalid": CODES["VALIDATION"], "forbidden": CODES["FORBIDDEN"]}
    for result in outcomes:
        result["opCode"] = opcodes.get(result["status"], "IA-500")
    partial = any(result.get("status") not in ("synced", "stored") for result in outcomes)
    return respond("SYNC_PARTIAL" if partial else "SYNCED", {"table": table_name, "items": outcomes}, 207 if partial else 200)


def register_sync_routes(app):
    def pull(table_name):
        spec = TABLES.get(table_name)
        if not spec:
            return respond("NOT_FOUND", status=404)
        actor = user()
        if not actor:
            return respond("UNAUTHORIZED", status=401)
        try:
            limit = int(request.args.get("limit", 20))
            offset = int(request.args.get("offset", 0))
            if not 1 <= limit <= PAGE_MAX or not 0 <= offset <= 1000000:
                raise ValueError()
            filters = scope_filters(get_db(), spec, actor, _actor_roles(get_db(), actor))
            if filters is None:
                return respond("FORBIDDEN", status=403)
            since = request.args.get("since")
            if since:
                _timestamp(since)
                filters["updated_at"] = "gte." + since
            rows = get_db().select(spec.table, filters, ",".join(spec.read_columns), limit, offset, "updated_at.asc")
            return respond("OK", {"table": table_name, "items": rows, "limit": limit, "offset": offset, "hasMore": len(rows) == limit, "since": since})
        except ScopeTooLarge:
            return respond("VALIDATION", status=422, message="The requested visibility scope is too large; narrow the sync to a table and time range.")
        except (ValueError, TypeError):
            return respond("VALIDATION", status=400, message="Invalid page or since timestamp.")
        except Exception as exc:
            app.logger.exception("Sync pull failed", exc_info=exc)
            return respond("UPSTREAM_ERROR", status=502)

    def push(table_name):
        try:
            return _push(table_name)
        except Exception as exc:
            app.logger.exception("Sync push failed", exc_info=exc)
            return respond("UPSTREAM_ERROR", status=502)

    def count(table_name):
        spec = TABLES.get(table_name)
        if not spec:
            return respond("NOT_FOUND", status=404)
        actor = user()
        if not actor:
            return respond("UNAUTHORIZED", status=401)
        try:
            db = get_db()
            filters = scope_filters(db, spec, actor, _actor_roles(db, actor))
            if filters is None:
                return respond("FORBIDDEN", status=403)
            return respond("OK", {"table": table_name, "count": db.count(spec.table, filters)})
        except ScopeTooLarge:
            return respond("VALIDATION", status=422, message="The requested visibility scope is too large.")
        except Exception as exc:
            app.logger.exception("Sync row count failed", exc_info=exc)
            return respond("UPSTREAM_ERROR", status=502)

    def full_sync():
        actor = user()
        if not actor:
            return respond("UNAUTHORIZED", status=401)
        db = get_db()
        roles = _actor_roles(db, actor)
        if not ROLE_ADMIN & roles:
            return respond("FORBIDDEN", status=403)
        try:
            limit = int(request.args.get("limit", 20))
            offset = int(request.args.get("offset", 0))
            if not 1 <= limit <= PAGE_MAX or not 0 <= offset <= 1000000:
                raise ValueError()
            def load(spec):
                return spec.table, db.select(spec.table, {}, ",".join(spec.read_columns), limit, offset, "updated_at.asc")
            with ThreadPoolExecutor(max_workers=6) as pool:
                tables = dict(pool.map(load, TABLES.values()))
            return respond("OK", {"tables": tables, "limit": limit, "offset": offset, "hasMore": {name: len(rows) == limit for name, rows in tables.items()}})
        except (ValueError, TypeError):
            return respond("VALIDATION", status=400)
        except Exception as exc:
            app.logger.exception("Full sync failed", exc_info=exc)
            return respond("UPSTREAM_ERROR", status=502)

    app.add_url_rule("/api/sync/full", "sync_full", full_sync, methods=["GET"])
    for name in TABLES:
        app.add_url_rule(f"/api/sync/{name}", f"sync_pull_{name}", pull, defaults={"table_name": name}, methods=["GET"])
        app.add_url_rule(f"/api/sync/{name}", f"sync_push_{name}", push, defaults={"table_name": name}, methods=["POST"])
        app.add_url_rule(f"/api/sync/{name}/count", f"sync_count_{name}", count, defaults={"table_name": name}, methods=["GET"])
